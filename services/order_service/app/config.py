import os
from dotenv import load_dotenv

load_dotenv()

INVENTORY_SERVICE_URL = os.environ["INVENTORY_SERVICE_URL"]
PAYMENT_SERVICE_URL = os.environ["PAYMENT_SERVICE_URL"]
RABBITMQ_HOST = os.environ["RABBITMQ_HOST"]