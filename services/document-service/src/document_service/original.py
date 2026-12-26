"""Read-only, digest-pinned private policy archive. Caller supplies no paths."""

import base64
import hashlib
import json
import re
from io import BytesIO
from pathlib import Path
from typing import Any

import pypdfium2 as pdf  # type: ignore[import-untyped]
from fastapi import HTTPException, Response
from PIL import ImageDraw
from pydantic import BaseModel, Field

from .evidence import NO_STORE, _pdf_lock
from .evidence import router as router

ROOT = Path("/opt/claimiq/policies")


class Citation(BaseModel):
    plan: str
    version: str
    clause: str = Field(min_length=1, max_length=100)
    quote: str = Field(max_length=5000)


def source(ref: Citation) -> bytes:
    try:
        index = json.loads((ROOT / "index.json").read_text(encoding="utf8"))
        digest = index[ref.plan][ref.version]
        if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError
        path = ROOT / (digest + ".pdf")
        if path.stat().st_size > 20 * 1024 * 1024:
            raise ValueError
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() == digest:
            return content
    except (ValueError, KeyError, TypeError, OSError):
        pass
    raise HTTPException(404, "Verified policy unavailable")


def locate(doc: Any, ref: Citation) -> dict[str, Any]:
    matches: list[tuple[int, tuple[int, int], str]] = []
    clauses = []
    for i in range(len(doc)):
        page = doc[i]
        try:
            text = page.get_textpage()
            value = text.get_text_range()
            if re.search(
                r"(?im)^\s*(?:clause\s+|§\s*)?"
                + re.escape(ref.clause)
                + r"(?:[.)])?\s+",
                value,
            ):
                clauses.append(i)
            if ref.quote.strip():
                search = text.search(ref.quote, match_case=True)
                while hit := search.get_next():
                    actual = text.get_text_range(*hit)
                    if actual.split() == ref.quote.split():
                        matches.append((i, hit, actual))
                        if len(matches) > 1:
                            break
        finally:
            page.close()
    result: dict[str, Any]
    if len(matches) == 1:
        i, (start, count), quotation = matches[0]
        result = {"page": i + 1, "quote": quotation}
    elif len(clauses) == 1:
        i = clauses[0]
        start = count = 0
        result = {"page": i + 1}
    else:
        return {"page": None}
    page = doc[i]
    try:
        if page.get_rotation() != 0 or page.get_bbox()[:2] != (0, 0):
            return result
        text = page.get_textpage()
        boxes = (
            [text.get_rect(j) for j in range(text.count_rects(start, count))]
            if count
            else []
        )
        result["highlighted"] = bool(boxes)
        scale = 1600 / max(page.get_size())
        bitmap = page.render(scale=scale)
        try:
            image = bitmap.to_pil().convert("RGB")
            draw = ImageDraw.Draw(image, "RGBA")
            for left, bottom, right, top in boxes:
                draw.rectangle(
                    (
                        left * scale,
                        image.height - top * scale,
                        right * scale,
                        image.height - bottom * scale,
                    ),
                    fill=(255, 199, 0, 86),
                )
            buffer = BytesIO()
            image.save(buffer, format="PNG")
            result["preview"] = base64.b64encode(buffer.getvalue()).decode()
        finally:
            bitmap.close()
        return result
    finally:
        page.close()


@router.post("/original")
def original(ref: Citation, response: Response, file: bool = False) -> Any:
    content = source(ref)
    if file:
        return Response(content, media_type="application/pdf", headers=NO_STORE)
    response.headers.update(NO_STORE)
    with _pdf_lock, pdf.PdfDocument(content) as doc:
        return {**locate(doc, ref), "digest": hashlib.sha256(content).hexdigest()}
