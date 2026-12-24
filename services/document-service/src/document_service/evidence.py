"""Private document endpoints for the authenticated claims service."""

import base64
import hashlib
import os
import secrets
import subprocess
import threading
from io import BytesIO
from typing import Annotated
from uuid import UUID

import psycopg
import pypdfium2 as pdf  # type: ignore[import-untyped]
from fastapi import APIRouter, Depends, Header, HTTPException, Response
from PIL import Image, ImageOps
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field
from pypdf.errors import PdfReadError

from .ocr import Record, recognize, review
from .receive import LIMIT, inspect_file

REVISION = "tesseract-eng-v2"
MAX_PAGES = 100
NO_STORE = {"Cache-Control": "no-store"}
# PDFium calls may not overlap, even calls on different documents.
_pdf_lock = threading.Lock()
_slots = threading.BoundedSemaphore(2)


def authorize(x_intake_key: Annotated[str, Header()] = "") -> None:
    expected = os.getenv("INTAKE_KEY")
    if not expected or not secrets.compare_digest(
        expected.encode(), x_intake_key.encode()
    ):
        raise HTTPException(404)


router = APIRouter(
    prefix="/internal", dependencies=[Depends(authorize)], include_in_schema=False
)


class Upload(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    files: list[
        Annotated[str, Field(min_length=1, max_length=((LIMIT + 2) // 3) * 4)]
    ] = Field(min_length=1, max_length=64)


def render(content: bytes, page: int) -> Image.Image:
    if page < 1:
        raise ValueError("Invalid page")
    if content.startswith(b"%PDF-"):
        with _pdf_lock, pdf.PdfDocument(content) as doc:
            source = doc[page - 1]
            try:
                scale = min(2.5, 2000 / max(source.get_size()))
                bitmap = source.render(scale=scale)
                try:
                    rendered: Image.Image = bitmap.to_pil().convert("L")
                    return rendered
                finally:
                    bitmap.close()
            finally:
                source.close()
    if page != 1:
        raise ValueError("Invalid image page")
    with Image.open(BytesIO(content), formats=["JPEG", "PNG"]) as image:
        return ImageOps.exif_transpose(image).convert("L")


def decode_files(payload: Upload) -> list[tuple[str, str, int, bytes]]:
    docs = []
    remaining = 80 * 1024 * 1024
    total_pages = 0
    for encoded in payload.files:
        data = base64.b64decode(encoded, validate=True)
        remaining -= len(data)
        if len(data) > LIMIT or remaining < 0:
            raise ValueError("Excess size")
        kind, count = inspect_file(data)
        total_pages += count
        if total_pages > MAX_PAGES:
            raise ValueError("Excess pages")
        docs.append((hashlib.sha256(data).hexdigest(), kind, count, data))
    return docs


@router.post("/upload/{job}")
def upload(job: UUID, payload: Upload) -> dict[str, int]:
    try:
        docs = decode_files(payload)
    except (ValueError, OSError, Image.DecompressionBombError, PdfReadError) as exc:
        raise HTTPException(422, "Invalid document") from exc
    with psycopg.connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)", (job.int >> 65,))
        rows = db.execute(
            "SELECT sha256 FROM app.eval_document WHERE job=%s ORDER BY ordinal", (job,)
        ).fetchall()
        if rows:
            if [r[0] for r in rows] != [doc[0] for doc in docs]:
                raise HTTPException(409, "Conflicting upload")
        else:
            with db.cursor() as cursor:
                cursor.executemany(
                    """INSERT INTO app.eval_document
                       (job, ordinal, sha256, kind, pages, content)
                       VALUES (%s,%s,%s,%s,%s,%s)""",
                    [(job, i, *doc) for i, doc in enumerate(docs)],
                )
    return {"received": len(docs)}


def _page(db: psycopg.Connection, job: UUID, ordinal: int, page: int) -> Image.Image:
    row = db.execute(
        """SELECT content FROM app.eval_document
           WHERE job=%s AND ordinal=%s AND %s BETWEEN 1 AND pages""",
        (job, ordinal, page),
    ).fetchone()
    if row is None:
        raise HTTPException(404)
    return render(row[0], page)


@router.get("/page/{job}/{ordinal}/{page}")
def preview(job: UUID, ordinal: int, page: int) -> Response:
    with psycopg.connect(autocommit=True) as db:
        image = _page(db, job, ordinal, page)
    data = BytesIO()
    image.save(data, format="PNG")
    return Response(data.getvalue(), media_type="image/png", headers=NO_STORE)


def _read(db: psycopg.Connection, job: UUID, ordinal: int, page: int) -> Record:
    key = (job, ordinal, page, REVISION)
    saved = db.execute(
        """SELECT evidence FROM app.eval_ocr
           WHERE job=%s AND ordinal=%s AND page=%s AND revision=%s""",
        key,
    ).fetchone()
    if saved:
        return dict(saved[0])
    result = recognize(_page(db, job, ordinal, page), ordinal, page)
    with db.transaction():
        db.execute(
            """INSERT INTO app.eval_ocr(job,ordinal,page,revision,evidence)
                      VALUES (%s,%s,%s,%s,%s)""",
            (*key, Jsonb(result)),
        )
        if result["kind"] == "bill":
            for method, value in _keys(result):
                db.execute(
                    """INSERT INTO app.eval_bill_key
                       (method,fingerprint,job,ordinal,page,revision)
                       VALUES (%s,%s,%s,%s,%s,%s)""",
                    (method, value, *key),
                )
    return result


def _keys(page: Record) -> set[tuple[str, str]]:
    keys = {("pixels", page["digest"])}
    for invoice in page["invoices"]:
        keys.add(("invoice", hashlib.sha256(invoice["number"].encode()).hexdigest()))
    return keys


def collect(db: psycopg.Connection, job: UUID) -> Record:
    # Session lock dies with this dedicated connection. No open transaction during OCR.
    lock = db.execute("SELECT pg_try_advisory_lock(%s)", (job.int >> 65,)).fetchone()
    if not lock or not lock[0]:
        raise HTTPException(409, "Extraction in progress")
    docs = db.execute(
        "SELECT ordinal,pages FROM app.eval_document WHERE job=%s ORDER BY ordinal",
        (job,),
    ).fetchall()
    if not docs:
        raise HTTPException(404)
    if sum(count for _, count in docs) > MAX_PAGES:
        raise HTTPException(422, "Excess pages")
    pages = [_read(db, job, n, p) for n, count in docs for p in range(1, count + 1)]
    issues = review({str(job): pages})[str(job)]
    # A repeated invoice is a candidate for investigation, never a denial.
    for page in pages:
        if page["kind"] != "bill":
            continue
        for method, value in _keys(page):
            if db.execute(
                """SELECT 1 FROM app.eval_bill_key
                        WHERE method=%s AND fingerprint=%s AND job<>%s LIMIT 1""",
                (method, value, job),
            ).fetchone():
                issues.add("cross_claim_bill_" + method)
    return {"pages": pages, "issues": sorted(issues), "revision": REVISION}


@router.post("/extract/{job}")
def extract(job: UUID, response: Response) -> Record:
    response.headers.update(NO_STORE)
    if not _slots.acquire(blocking=False):
        raise HTTPException(503, "OCR at capacity", headers={"Retry-After": "3"})
    try:
        with psycopg.connect(autocommit=True) as db:
            return collect(db, job)
    except subprocess.SubprocessError as exc:
        raise HTTPException(503, "OCR unavailable") from exc
    except (
        ValueError,
        IndexError,
        pdf.PdfiumError,
        Image.DecompressionBombError,
    ) as exc:
        raise HTTPException(422, "Unreadable evidence") from exc
    finally:
        _slots.release()
