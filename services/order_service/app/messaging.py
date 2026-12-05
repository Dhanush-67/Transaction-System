import json
import pika
import os

RABBITMQ_USER = os.environ["RABBITMQ_USER"]
RABBITMQ_PASSWORD = os.environ["RABBITMQ_PASSWORD"]
RABBITMQ_HOST = os.environ["RABBITMQ_HOST"]

def publish_recovery_job(order_id: int):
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

    try:
        channel = connection.channel()

        channel.queue_declare(
            queue="order_recovery",
            durable=True
        )

        channel.confirm_delivery()

        channel.basic_publish(
            exchange="",
            routing_key="order_recovery",
            body=json.dumps({"order_id": order_id}),
            properties=pika.BasicProperties(
                delivery_mode=2
            ),
            mandatory=True
        )
    finally:
        connection.close()