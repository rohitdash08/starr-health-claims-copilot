import json
import time
import uuid

import pika

from broker import (
    MAIN_EXCHANGE,
    MAX_RETRIES,
    RETRY_EXCHANGE,
    SERVICE_QUEUES,
    create_connection,
    declare_exchanges,
    declare_queue_group,
)


def publish_message(channel, exchange, queue_name, payload, retry_count=0):
    """Publish a persistent message with publisher confirmations enabled."""

    channel.basic_publish(
        exchange=exchange,
        routing_key=queue_name,
        body=json.dumps(payload).encode(),
        mandatory=True,
        properties=pika.BasicProperties(
            content_type="application/json",
            delivery_mode=2,
            message_id=payload["event_id"],
            headers={"retry_count": retry_count},
        ),
    )


def receive_message(channel, queue_name, timeout=30):
    """Poll until a message arrives or the verification times out."""

    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        method, properties, body = channel.basic_get(
            queue=queue_name,
            auto_ack=False,
        )

        if method:
            return method, properties, json.loads(body)

        time.sleep(0.5)

    raise TimeoutError(f"No message received from {queue_name}")


def verify_service_queues(channel):
    """Verify that all expected service queues exist."""

    for queue_name in SERVICE_QUEUES:
        for suffix in ("", ".retry", ".dlq"):
            name = f"{queue_name}{suffix}"

            channel.queue_declare(
                queue=name,
                passive=True,
            )

            print(f"[PASS] Queue exists: {name}")


def verify_delivery(channel, queue_name):
    """Verify successful publishing, consumption and acknowledgement."""

    payload = {
        "event_id": str(uuid.uuid4()),
        "claim_id": "TEST-CLAIM-001",
        "event_type": "claim.received.v1",
    }

    publish_message(
        channel,
        MAIN_EXCHANGE,
        queue_name,
        payload,
    )

    method, properties, received = receive_message(
        channel,
        queue_name,
    )

    assert received == payload
    assert properties.delivery_mode == 2

    channel.basic_ack(method.delivery_tag)

    print("[PASS] Persistent message published and acknowledged")


def verify_redelivery(channel, queue_name):
    """Verify redelivery of an unacknowledged message."""

    payload = {
        "event_id": str(uuid.uuid4()),
        "claim_id": "TEST-CLAIM-002",
    }

    publish_message(channel, MAIN_EXCHANGE, queue_name, payload)

    method, _, received = receive_message(channel, queue_name)

    assert received == payload

    channel.basic_nack(
        delivery_tag=method.delivery_tag,
        requeue=True,
    )

    method, _, redelivered = receive_message(channel, queue_name)

    assert method.redelivered
    assert redelivered == payload

    channel.basic_ack(method.delivery_tag)

    print("[PASS] Unacknowledged message redelivery")


def verify_retry_and_dead_letter(channel, queue_name):
    """Verify bounded retries followed by dead-letter routing."""

    payload = {
        "event_id": str(uuid.uuid4()),
        "claim_id": "TEST-CLAIM-003",
        "event_type": "document.processing.v1",
    }

    publish_message(channel, MAIN_EXCHANGE, queue_name, payload)

    for attempt in range(MAX_RETRIES + 1):
        method, properties, received = receive_message(
            channel,
            queue_name,
            timeout=40,
        )

        assert received == payload

        retry_count = properties.headers.get("retry_count", 0)

        assert retry_count == attempt

        if retry_count < MAX_RETRIES:
            print(f"[PASS] Processing attempt {attempt + 1}")

            # Publish the replacement before acknowledging the original.
            publish_message(
                channel,
                RETRY_EXCHANGE,
                queue_name,
                received,
                retry_count=retry_count + 1,
            )

            channel.basic_ack(method.delivery_tag)

            print(f"[PASS] Retry {retry_count + 1} scheduled")

        else:
            # Exhausted retries must enter the dead-letter queue.
            channel.basic_reject(
                delivery_tag=method.delivery_tag,
                requeue=False,
            )

    method, properties, received = receive_message(
        channel,
        f"{queue_name}.dlq",
    )

    assert received == payload
    assert properties.headers["retry_count"] == MAX_RETRIES

    channel.basic_ack(method.delivery_tag)

    print("[PASS] Retry limit enforced")
    print("[PASS] Dead-letter routing verified")


def verify_unroutable_message(channel):
    """Verify an invalid routing key cannot silently lose a message."""

    payload = {
        "event_id": str(uuid.uuid4()),
        "claim_id": "TEST-CLAIM-004",
    }

    try:
        publish_message(
            channel,
            MAIN_EXCHANGE,
            f"unknown.{uuid.uuid4().hex}",
            payload,
        )

    except pika.exceptions.UnroutableError:
        print("[PASS] Unroutable message detected")
        return

    raise AssertionError("Unroutable message was not detected")


def main():
    """Run integration tests using an isolated verification queue."""

    connection = create_connection()

    test_queue = f"verification.{uuid.uuid4().hex}"

    try:
        channel = connection.channel()
        channel.confirm_delivery()

        declare_exchanges(channel)

        verify_service_queues(channel)

        # Avoid consuming or deleting real service messages.
        declare_queue_group(channel, test_queue)

        verify_delivery(channel, test_queue)
        verify_redelivery(channel, test_queue)
        verify_retry_and_dead_letter(channel, test_queue)
        verify_unroutable_message(channel)

        print("\nAll RabbitMQ messaging tests passed.")

    finally:
        if connection.is_open:
            cleanup = connection.channel()

            for suffix in ("", ".retry", ".dlq"):
                cleanup.queue_delete(
                    queue=f"{test_queue}{suffix}",
                )

            connection.close()


if __name__ == "__main__":
    main()
