import sys

from broker import MAIN_EXCHANGE, create_connection
from verify_broker import publish_message, receive_message


QUEUE_NAME = "verification.persistence"


def main():
    action = sys.argv[1]

    connection = create_connection()

    try:
        channel = connection.channel()
        channel.confirm_delivery()

        channel.queue_declare(
            queue=QUEUE_NAME,
            durable=True,
            arguments={"x-queue-type": "quorum"},
        )

        channel.queue_bind(
            queue=QUEUE_NAME,
            exchange=MAIN_EXCHANGE,
            routing_key=QUEUE_NAME,
        )

        if action == "publish":
            payload = {
                "event_id": "claimiq-persistence-verification",
                "claim_id": "PERSISTENCE-001",
            }

            publish_message(
                channel,
                MAIN_EXCHANGE,
                QUEUE_NAME,
                payload,
            )

            print("[PASS] Persistent verification message published")

        elif action == "consume":
            method, properties, payload = receive_message(
                channel,
                QUEUE_NAME,
            )

            assert payload["claim_id"] == "PERSISTENCE-001"
            assert properties.delivery_mode == 2

            channel.basic_ack(method.delivery_tag)

            channel.queue_delete(queue=QUEUE_NAME)

            print("[PASS] Message survived RabbitMQ restart")

        else:
            raise ValueError("Expected publish or consume")

    finally:
        connection.close()


if __name__ == "__main__":
    main()
