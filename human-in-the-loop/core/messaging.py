import json
import threading
from collections.abc import Callable

import pika

from core.config import RABBITMQ_URL
from core.logger import log


APPROVAL_REQUESTED = "approval.requested"
APPROVAL_DECIDED = "approval.decided"


def publish(queue: str, message: dict) -> None:
    # A short-lived connection on purpose: a long-lived one would miss
    # heartbeats while the console waits on input() and the broker would close it.
    connection = pika.BlockingConnection(pika.URLParameters(RABBITMQ_URL))
    try:
        channel = connection.channel()
        channel.queue_declare(queue=queue, durable=True)
        channel.basic_publish(
            exchange="",
            routing_key=queue,
            body=json.dumps(message),
            properties=pika.BasicProperties(delivery_mode=pika.DeliveryMode.Persistent),
        )
    finally:
        connection.close()


def start_consumer(queue: str, handler: Callable[[dict], None]) -> None:
    """Consumes `queue` in a background thread, so the console keeps input().

    The thread has its own connection: pika connections must not be shared
    between threads. Handlers should be short; the database holds the state.
    """

    def on_message(channel, method, properties, body) -> None:
        try:
            handler(json.loads(body))
        except Exception as exc:
            log(f"Failed to handle a message from {queue}", str(exc))
        # Ack after the handler: the state is already saved in the database.
        channel.basic_ack(delivery_tag=method.delivery_tag)

    def consume() -> None:
        connection = pika.BlockingConnection(pika.URLParameters(RABBITMQ_URL))
        channel = connection.channel()
        channel.queue_declare(queue=queue, durable=True)
        channel.basic_qos(prefetch_count=1)
        channel.basic_consume(queue=queue, on_message_callback=on_message)
        channel.start_consuming()

    # daemon: the thread stops together with the console app.
    threading.Thread(target=consume, daemon=True).start()
