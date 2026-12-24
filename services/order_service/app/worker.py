import logging
import json
import pika
import time
import socket
from services.order_service.app.database import SessionLocal
from services.order_service.app.models import Order
from services.order_service.app.recovery import (
    resolve_unknown_payment,
    recover_compensation,
)

from services.order_service.app.config import (
    RABBITMQ_HOST,
    RABBITMQ_USER,
    RABBITMQ_PASSWORD,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def run_worker():
    credentials = pika.PlainCredentials(
        RABBITMQ_USER,
        RABBITMQ_PASSWORD
    )

    connection = pika.BlockingConnection(
        pika.ConnectionParameters(
            host=RABBITMQ_HOST,
            credentials=credentials
        )
    )

    channel = connection.channel()

    channel.queue_declare(
        queue="order_recovery",
        durable=True
    )

    channel.queue_declare(
        queue="order_recovery_retry",
        durable=True,
        arguments={
            "x-message-ttl": 10000,
            "x-dead-letter-exchange": "",
            "x-dead-letter-routing-key": "order_recovery",
        }
    )

    channel.queue_declare(
        queue="order_recovery_dlq",
        durable=True
    )

    channel.basic_qos(prefetch_count=1)

    channel.basic_consume(
        queue="order_recovery",
        on_message_callback=process_message,
        auto_ack=False
    )

    channel.confirm_delivery()
    channel.start_consuming()


def process_message(ch, method, properties, body):
    message = json.loads(body)
    order_id = message["order_id"]
    retry_count = message.get("retry_count", 0)
    MAX_RETRIES = 5

    logger.info("Received recovery job for order %s", order_id)

    recovery_complete = False

    try:
        with SessionLocal() as db:
            order = db.get(Order, order_id)

            if order is None:
                recovery_complete = True

            else:
                if order.status == "PAYMENT_UNKNOWN":
                    resolve_unknown_payment(order, db)

                if order.status == "PENDING_COMPENSATION":
                    recover_compensation(order, db)

                if order.status in ("COMPLETED", "FAILED"):
                    recovery_complete = True

    except Exception:
        logger.exception("Failed to recover order %s", order_id)

    if recovery_complete:
        ch.basic_ack(delivery_tag=method.delivery_tag)
        logger.info("Recovery complete for order %s", order_id)
    
    else:
        retry_count += 1

        if retry_count >= MAX_RETRIES:
            destination = "order_recovery_dlq"
            logger.warning(
                "Order %s exhausted retries. Moving to DLQ.",
                order_id
            )
        else:
            destination = "order_recovery_retry"
            logger.info(
                "Order %s: retry %s/%s",
                order_id,
                retry_count,
                MAX_RETRIES
            )

        ch.basic_publish(
            exchange="",
            routing_key=destination,
            body=json.dumps({
                "order_id": order_id,
                "retry_count": retry_count
            }),
            properties=pika.BasicProperties(delivery_mode=2),
            mandatory=True
        )

        ch.basic_ack(delivery_tag=method.delivery_tag)

if __name__ == "__main__":
    while True:
        try:
            run_worker()
        except(pika.exceptions.AMQPConnectionError, socket.gaierror):
            logger.exception("RabbitMQ connection lost. Retrying in 5 seconds...")
            time.sleep(5)

