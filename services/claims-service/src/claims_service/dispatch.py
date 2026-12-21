"""One short transaction per confirmed publication. Redelivery is expected."""

import json
import os
import time

import pika
import psycopg
from pika.exceptions import AMQPError


def run() -> None:
    while True:
        try:
            conn = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
            try:
                channel = conn.channel()
                channel.confirm_delivery()
                with psycopg.connect(autocommit=True) as db:
                    while True:
                        with db.transaction():
                            row = db.execute("""SELECT job FROM app.eval_outbox
                                WHERE sent_at IS NULL
                                LIMIT 1 FOR UPDATE SKIP LOCKED""").fetchone()
                            if row:
                                job = str(row[0])
                                channel.basic_publish(
                                    "claimiq.direct",
                                    "documents.process",
                                    json.dumps(
                                        {"type": "claim.received.v1", "job": job}
                                    ).encode(),
                                    pika.BasicProperties(
                                        message_id=job,
                                        delivery_mode=2,
                                        content_type="application/json",
                                    ),
                                    mandatory=True,
                                )
                                db.execute(
                                    """UPDATE app.eval_outbox SET sent_at=now()
                                    WHERE job=%s""",
                                    (job,),
                                )
                        conn.sleep(0.02 if row else 0.2)
            finally:
                if conn.is_open:
                    conn.close()
        except (AMQPError, psycopg.Error, OSError) as exc:
            print("Dispatch paused:", type(exc).__name__, flush=True)
            time.sleep(3)


if __name__ == "__main__":
    run()
