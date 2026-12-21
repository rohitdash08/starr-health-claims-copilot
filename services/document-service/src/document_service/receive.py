"""Local ingestion worker. Store each verified attachment once, in source order."""

import hashlib
import json
import os
import time
from io import BytesIO
from typing import Any
from uuid import UUID

import httpx
import pika
import psycopg
from pika.exceptions import AMQPError
from PIL import Image
from pypdf import PdfReader
from pypdf.errors import PdfReadError

LIMIT = 20 * 1024 * 1024
QUEUE = "documents.process"


def inspect_file(data: bytes) -> tuple[str, int]:
    if data.startswith(b"%PDF-"):
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted or not 1 <= len(reader.pages) <= 100:
            raise ValueError("Unsupported PDF")
        return "pdf", len(reader.pages)
    with Image.open(BytesIO(data), formats=["JPEG", "PNG"]) as image:
        if image.width * image.height > 32_000_000:
            raise ValueError("Too many pixels")
        kind = str(image.format).lower()
        image.verify()
    with Image.open(BytesIO(data), formats=["JPEG", "PNG"]) as image:
        image.load()
    return kind, 1


def download(client: httpx.Client, url: str, remaining: int) -> bytes:
    target = httpx.URL(url)
    allowed = os.environ["EVAL_FILE_ORIGIN"].rstrip("/")
    if not str(target).startswith(allowed + "/") or target.userinfo:
        raise ValueError("Origin mismatch")
    if target.scheme != "https" and not (
        os.getenv("CLAIMIQ_FIXTURE") == "1" and allowed == "http://127.0.0.1:18761"
    ):
        raise ValueError("HTTPS required")
    buf = bytearray()
    with client.stream(
        "GET", target, headers={"Accept-Encoding": "identity"}
    ) as response:
        response.raise_for_status()
        for chunk in response.iter_raw(65536):
            if len(buf) + len(chunk) > min(LIMIT, remaining):
                raise ValueError("Size limit")
            buf.extend(chunk)
    return bytes(buf)


def notify(client: httpx.Client, job: UUID, action: str) -> dict[str, Any]:
    endpoint = os.environ["CLAIMS_INTERNAL_BASE"]
    response = client.post(
        f"{endpoint}/internal/intake/{job}/{action}",
        headers={"X-Intake-Key": os.environ["INTAKE_KEY"]},
    )
    response.raise_for_status()
    return dict(response.json())


def ingest(client: httpx.Client, job: UUID) -> None:
    task = notify(client, job, "start")
    if task.get("done"):
        return
    budget = 80 * 1024 * 1024
    with psycopg.connect(autocommit=True) as db:
        for ordinal, url in enumerate(task["files"]):
            saved = db.execute(
                """SELECT octet_length(content) FROM app.eval_document
                WHERE job=%s AND ordinal=%s""",
                (job, ordinal),
            ).fetchone()
            if saved:
                budget -= saved[0]
                continue
            data = download(client, url, budget)
            kind, pages = inspect_file(data)
            digest = hashlib.sha256(data).hexdigest()
            db.execute(
                """INSERT INTO app.eval_document(job, ordinal,sha256,kind,pages,content)
                VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                (job, ordinal, digest, kind, pages, data),
            )
            budget -= len(data)
    notify(client, job, "received")


def consume() -> None:
    conn = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
    try:
        channel = conn.channel()
        channel.confirm_delivery()
        with httpx.Client(
            timeout=10, follow_redirects=False, trust_env=False
        ) as client:
            while True:
                method, props, body = channel.basic_get(QUEUE, auto_ack=False)
                if not method:
                    conn.sleep(0.15)
                    continue
                tag = method.delivery_tag
                if tag is None or body is None or props is None:
                    raise RuntimeError("Incomplete broker delivery")
                try:
                    event = json.loads(body)
                    if event["type"] != "claim.received.v1":
                        raise ValueError("Unknown event")
                    job = UUID(event["job"])
                except (ValueError, TypeError, KeyError, AttributeError):
                    channel.basic_reject(tag, requeue=False)
                    continue
                try:
                    ingest(client, job)
                except Exception as exc:
                    retries = int((props.headers or {}).get("retry_count", 0))
                    print("Ingestion error:", type(exc).__name__, flush=True)
                    if retries >= 3 or isinstance(
                        exc, (ValueError, PdfReadError, Image.DecompressionBombError)
                    ):
                        notify(client, job, "failed")
                        channel.basic_reject(tag, requeue=False)
                        continue
                    channel.basic_publish(
                        "claimiq.retry",
                        QUEUE,
                        body,
                        pika.BasicProperties(
                            delivery_mode=2,
                            message_id=str(job),
                            headers={"retry_count": retries + 1},
                        ),
                        mandatory=True,
                    )
                channel.basic_ack(tag)
    finally:
        if conn.is_open:
            conn.close()


def run() -> None:
    while True:
        try:
            consume()
        except (AMQPError, httpx.HTTPError, OSError) as exc:
            print("Worker reconnect:", type(exc).__name__, flush=True)
            time.sleep(3)


if __name__ == "__main__":
    run()
