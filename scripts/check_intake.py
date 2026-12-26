"""Local real-file smoke test. Use only with a dedicated local ClaimIQ stack."""

import argparse
import hashlib
import json
import os
import secrets
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

import httpx
import psycopg
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8002"
ORIGIN = "http://127.0.0.1:18761"


def check(condition, label):
    if not condition:
        raise RuntimeError(label)
    print("PASS", label, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true")
    parser.add_argument("pack", type=Path)
    parser.add_argument("--claim", default="CLM001")
    parser.add_argument("--env", type=Path, default=ROOT / ".env")
    args = parser.parse_args()
    cfg = dotenv_values(args.env, interpolate=False)
    data = json.loads((args.pack / "claims_index.json").read_text(encoding="utf-8-sig"))
    claim = next(x for x in data if x["claim_id"] == args.claim)
    files = {}

    def manifest(item):
        cid = item["claim_id"]
        folder = (args.pack / "claims" / cid).resolve()
        if not folder.is_relative_to((args.pack / "claims").resolve()):
            raise ValueError("Unsafe directory")
        urls = []
        for i, name in enumerate(item["files"]):
            path = (folder / name).resolve()
            if path.parent != folder:
                raise ValueError("Unsafe filename")
            key = f"/attachment/{cid}/{i}"
            files[key] = path.read_bytes()
            urls.append(ORIGIN + key)
        return {**item, "files": urls, "network": True}

    body = manifest(claim)
    expected = [hashlib.sha256(blob).hexdigest() for blob in files.values()]

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in files:
                return self.send_error(404)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(files[self.path])

        def log_message(self, *args):
            pass

    def pg(service, role):
        return dict(
            PGHOST="127.0.0.1",
            PGPORT=cfg["POSTGRES_HOST_PORT"],
            PGDATABASE="claimiq_" + service,
            PGUSER=service + "_" + role,
            PGPASSWORD=cfg[f"{service.upper()}_DB_{role.upper()}_PASSWORD"],
        )

    def connect(service, role="app"):
        return psycopg.connect(
            **{
                k[2:].lower().replace("database", "dbname"): v
                for k, v in pg(service, role).items()
            }
        )

    def directory(service):
        return ROOT / "services" / f"{service}-service"

    def python(service):
        return (
            directory(service)
            / ".venv"
            / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        )

    for service, db in [("claims", "claims"), ("document", "documents")]:
        with connect(db, "migrator") as conn:
            conn.execute(
                (
                    directory(service) / "src" / f"{service}_service" / "intake.sql"
                ).read_text()
            )
    auth = (
        quote(cfg["RABBITMQ_DEFAULT_USER"], safe="")
        + ":"
        + quote(cfg["RABBITMQ_DEFAULT_PASS"], safe="")
    )
    amqp = f"amqp://{auth}@127.0.0.1:{cfg['RABBITMQ_HOST_PORT']}/{quote(cfg['RABBITMQ_DEFAULT_VHOST'], safe='')}?heartbeat=300&blocked_connection_timeout=15"
    key = secrets.token_hex(32)
    procs = []

    def launch(service, module):
        env = {
            **os.environ,
            **pg("claims" if service == "claims" else "documents", "app"),
            "ENABLE_EVAL_API": "true",
            "CLAIMIQ_FIXTURE": "1",
            "CLAIMS_HOST": "127.0.0.1",
            "CLAIMS_PORT": "8002",
            "EVAL_PUBLIC_BASE": BASE,
            "EVAL_FILE_ORIGIN": ORIGIN,
            "EVAL_FILE_ORIGINS": ORIGIN,
            "INTAKE_KEY": key,
            "CLAIMS_INTERNAL_BASE": BASE,
            "AMQP_URL": amqp,
        }
        env.pop("PYTHONPATH", None)
        procs.append(
            subprocess.Popen(
                [str(python(service)), "-m", module], cwd=directory(service), env=env
            )
        )

    with (
        ThreadingHTTPServer(("127.0.0.1", 18761), Handler) as server,
        httpx.Client(base_url=BASE, trust_env=False) as client,
    ):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            import socket

            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 8002))
            launch("claims", "claims_service")
            for _ in range(100):
                if procs[0].poll() is not None:
                    raise RuntimeError("API startup failed")
                try:
                    if client.get("/health/ready").is_success:
                        break
                except httpx.ConnectError:
                    pass
                time.sleep(0.15)
            route = "/api/eval/claims"
            for bad in [[], ["http://127.0.0.1:8002/health/live"], ["file:///private"]]:
                check(
                    client.post(route, json={**body, "files": bad}).status_code == 422,
                    "invalid files rejected",
                )

            def submit(_):
                return client.post(route, json=body)

            with ThreadPoolExecutor(2) as pool:
                responses = list(pool.map(submit, range(2)))
            check(
                all(
                    r.status_code == 202 and set(r.json()) == {"status_url"}
                    for r in responses
                ),
                "exact POST response",
            )
            url = responses[0].json()["status_url"]
            check(
                url == responses[1].json()["status_url"]
                and url.startswith(BASE + "/api/eval/claims/status/"),
                "concurrent idempotency",
            )
            check(
                client.post(route, json={**body, "network": False}).status_code == 409,
                "conflict",
            )
            job = url.split("/")[-1]
            check(
                client.post("/internal/intake/" + job + "/start").status_code == 404,
                "private file manifest",
            )
            check(
                client.get(route + "/status/" + str(uuid4())).status_code == 404,
                "unknown status",
            )
            check(
                client.get(url).json()["status"] in ("queued", "processing"),
                "durable intake",
            )
            launch("document", "document_service.receive")
            launch("claims", "claims_service.dispatch")
            for _ in range(120):
                with connect("claims") as conn:
                    received, sent = conn.execute(
                        "SELECT received_at,sent_at FROM app.eval_intake JOIN app.eval_outbox USING(job) WHERE job=%s",
                        (job,),
                    ).fetchone()
                if sent and received:
                    break
                if any(p.poll() is not None for p in procs):
                    raise RuntimeError("Process exited")
                time.sleep(0.5)
            check(bool(sent and received), "confirmed publication and worker receipt")
            with connect("documents") as conn:
                rows = conn.execute(
                    "SELECT content,kind,pages FROM app.eval_document WHERE job=%s ORDER BY ordinal",
                    (job,),
                ).fetchall()
            check(
                [hashlib.sha256(bytes(r[0])).hexdigest() for r in rows] == expected,
                "all document bytes and order match",
            )
            check(
                client.get(url).json() == {"status": "processing"},
                "awaiting extraction",
            )
            if args.all:
                for item in data:
                    if item == claim:
                        continue
                    request = manifest(item)
                    result = client.post(route, json=request)
                    result.raise_for_status()
                    status_url = result.json()["status_url"]
                    jid = status_url.split("/")[-1]
                    for _ in range(300):
                        with connect("claims") as conn:
                            ready = conn.execute(
                                "SELECT received_at IS NOT NULL FROM app.eval_intake WHERE job=%s",
                                (jid,),
                            ).fetchone()[0]
                        if ready:
                            break
                        time.sleep(0.2)
                    if not ready:
                        raise TimeoutError(item["claim_id"])
                    with connect("documents") as conn:
                        parts = conn.execute(
                            "SELECT content FROM app.eval_document WHERE job=%s ORDER BY ordinal",
                            (jid,),
                        ).fetchall()
                    check(
                        [bytes(r[0]) for r in parts]
                        == [files[u[len(ORIGIN) :]] for u in request["files"]],
                        item["claim_id"] + " matched",
                    )
                print(
                    "Verified", len(data), "claims and", len(files), "files", flush=True
                )
            print(args.claim, len(rows), "documents", sum(r[2] for r in rows), "pages")
        finally:
            for p in reversed(procs):
                if p.poll() is None:
                    p.terminate()
                p.wait(timeout=10)
            server.shutdown()


if __name__ == "__main__":
    main()
