import os
from pathlib import Path

import pika
from dotenv import load_dotenv


# Resolve the repository root independently of the working directory.
ROOT = Path(__file__).resolve().parents[3]

load_dotenv(ROOT / ".env")


MAIN_EXCHANGE = "claimiq.direct"
RETRY_EXCHANGE = "claimiq.retry"
DEAD_EXCHANGE = "claimiq.dead"

RETRY_DELAY_MS = 10_000
MAX_RETRIES = 3


SERVICE_QUEUES = (
    "claims.events",
    "documents.process",
    "policy.index",
    "adjudication.process",
    "integration.submit",
)


def create_connection():
    """Create an authenticated RabbitMQ connection."""

    credentials = pika.PlainCredentials(
        username=os.environ["RABBITMQ_DEFAULT_USER"],
        password=os.environ["RABBITMQ_DEFAULT_PASS"],
    )

    parameters = pika.ConnectionParameters(
        host=os.getenv("RABBITMQ_HOST", "127.0.0.1"),
        port=int(os.getenv("RABBITMQ_HOST_PORT", "5672")),
        virtual_host=os.environ["RABBITMQ_DEFAULT_VHOST"],
        credentials=credentials,
        heartbeat=60,
        blocked_connection_timeout=30,
        connection_attempts=3,
        retry_delay=2,
    )

    return pika.BlockingConnection(parameters)


def declare_exchanges(channel):
    """Create durable messaging exchanges."""

    for exchange in (
        MAIN_EXCHANGE,
        RETRY_EXCHANGE,
        DEAD_EXCHANGE,
    ):
        channel.exchange_declare(
            exchange=exchange,
            exchange_type="direct",
            durable=True,
        )


def declare_queue_group(channel, queue_name):
    """Create a primary queue, retry queue and dead-letter queue."""

    retry_queue = f"{queue_name}.retry"
    dead_queue = f"{queue_name}.dlq"

    # Failed messages remain here for investigation.
    channel.queue_declare(
        queue=dead_queue,
        durable=True,
        arguments={
            "x-queue-type": "quorum",
        },
    )

    channel.queue_bind(
        queue=dead_queue,
        exchange=DEAD_EXCHANGE,
        routing_key=queue_name,
    )

    # Messages wait here before returning to the primary queue.
    channel.queue_declare(
        queue=retry_queue,
        durable=True,
        arguments={
            "x-queue-type": "quorum",
            "x-message-ttl": RETRY_DELAY_MS,
            "x-dead-letter-exchange": MAIN_EXCHANGE,
            "x-dead-letter-routing-key": queue_name,
            "x-dead-letter-strategy": "at-least-once",
            "x-overflow": "reject-publish",
        },
    )

    channel.queue_bind(
        queue=retry_queue,
        exchange=RETRY_EXCHANGE,
        routing_key=queue_name,
    )

    # Primary work queue.
    channel.queue_declare(
        queue=queue_name,
        durable=True,
        arguments={
            "x-queue-type": "quorum",
            "x-dead-letter-exchange": DEAD_EXCHANGE,
            "x-dead-letter-routing-key": queue_name,
            "x-dead-letter-strategy": "at-least-once",
            "x-overflow": "reject-publish",
            "x-delivery-limit": 5,
        },
    )

    channel.queue_bind(
        queue=queue_name,
        exchange=MAIN_EXCHANGE,
        routing_key=queue_name,
    )


def setup_broker():
    """Provision the complete ClaimIQ RabbitMQ topology."""

    connection = create_connection()

    try:
        channel = connection.channel()

        declare_exchanges(channel)

        for queue_name in SERVICE_QUEUES:
            declare_queue_group(channel, queue_name)
            print(f"[PASS] Configured {queue_name}")

        print("\nRabbitMQ topology initialized successfully.")
        print(f"Exchanges: 3")
        print(f"Service queues: {len(SERVICE_QUEUES) * 3}")

    finally:
        connection.close()


if __name__ == "__main__":
    setup_broker()
