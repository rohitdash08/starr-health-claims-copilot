"""Container-only bootstrap and broker URI encoding."""

import os
import runpy
import sys
from pathlib import Path
from urllib.parse import quote


def main():
    task = sys.argv[1]
    if task == "migrate":
        import psycopg

        root = Path(__file__).parent
        for db in ("claims", "documents", "integration", "policy"):
            with psycopg.connect(
                host="postgres",
                dbname="claimiq_" + db,
                user=db + "_migrator",
                password=os.environ[db.upper() + "_DB_MIGRATOR_PASSWORD"],
            ) as conn:
                conn.execute((root / (db + ".sql")).read_text(encoding="utf8"))
        runpy.run_path(str(root / "messaging/broker.py"), run_name="__main__")
    elif task in {"claims_service.dispatch", "document_service.receive"}:
        user, password, vhost = (
            quote(os.environ["RABBITMQ_DEFAULT_" + key], safe="")
            for key in ("USER", "PASS", "VHOST")
        )
        os.environ["AMQP_URL"] = (
            f"amqp://{user}:{password}@rabbitmq:5672/{vhost}?heartbeat=300&blocked_connection_timeout=15"
        )
        runpy.run_module(task, run_name="__main__")
    else:
        raise ValueError("Unknown pilot task")


if __name__ == "__main__":
    main()
