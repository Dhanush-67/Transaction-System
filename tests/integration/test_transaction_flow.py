import unittest
import httpx
import random
import subprocess
import time

ORDER_SERVICE_URL = "http://localhost:8001"
INVENTORY_SERVICE_URL = "http://localhost:8002"
PAYMENT_SERVICE_URL = "http://localhost:8003"


class TransactionFlowTest(unittest.TestCase):

    def setUp(self):
        self.product_id = random.randint(1, 2_000_000_000)

    def wait_for_order_status(
        self,
        order_id,
        expected_status,
        timeout=45,
        poll_interval=2
    ):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            order_status = httpx.get(f"{ORDER_SERVICE_URL}/orders/{order_id}")
            if order_status.status_code == 200 and order_status.json()["status"] == expected_status:
                return True
            time.sleep(poll_interval)
        return False

    def create_inventory_item(self, quantity=10):
        response = httpx.post(
            f"{INVENTORY_SERVICE_URL}/items",
            json={"product_id": self.product_id, "quantity": quantity},
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response

    def place_order(self, customer_id=1, amount=25.0, quantity=5):
        return httpx.post(
            f"{ORDER_SERVICE_URL}/orders",
            json={
                "customer_id": customer_id,
                "amount": amount,
                "item": {"product_id": self.product_id, "quantity": quantity},
            },
        )

    def assert_order_status(self, order_id, expected_status):
        response = httpx.get(
            f"{ORDER_SERVICE_URL}/orders/{order_id}"
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], expected_status)

    def assert_inventory(self, available, reserved):
        response = httpx.get(f"{INVENTORY_SERVICE_URL}/items/{self.product_id}")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["available_quantity"], available)
        self.assertEqual(response.json()["reserved_quantity"], reserved)

    def assert_payment_status(self, order_id, expected_status):
        response = httpx.get(
            f"{PAYMENT_SERVICE_URL}/payments/by-order/{order_id}"
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], expected_status)

    def create_payment(self, order_id, amount=25.0):
        response = httpx.post(
            f"{PAYMENT_SERVICE_URL}/payments",
            json={"order_id": order_id, "amount": amount},
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response

    def start_services(self, *services):
        subprocess.run(
            [
                "docker", "compose", "up", "-d",
                "--wait", "--wait-timeout", "120", *services,
            ],
            check=True,
        )

    def stop_services(self, *services):
        subprocess.run(["docker", "compose", "stop", *services], check=True)

    def test_successful_order(self):
        self.create_inventory_item()

        order_status = self.place_order()

        self.assertEqual(order_status.status_code, 201, order_status.text)
        self.assertEqual(order_status.json()["status"], "COMPLETED")

        order_id = order_status.json()["order_id"]
        self.assert_order_status(order_id, "COMPLETED")

        self.assert_payment_status(order_id, "SUCCEEDED")

        self.assert_inventory(available=5, reserved=0)

    def test_automatic_payment_recovery(self):
        self.create_inventory_item()

        self.addCleanup(self.start_services, "payment-service")

        self.stop_services("payment-service")

        order_status = self.place_order()

        self.assertEqual(order_status.status_code, 503, order_status.text)

        error_detail = order_status.json()["detail"]
        self.assertEqual(error_detail["status"], "PAYMENT_UNKNOWN")
        order_id = error_detail["order_id"]

        self.assert_inventory(available=10, reserved=5)

        self.start_services("payment-service")

        self.create_payment(order_id)

        self.assertTrue(
            self.wait_for_order_status(order_id, "FAILED"),
            f"Order {order_id} did not reach FAILED before timeout",
        )

        self.assert_inventory(available=10, reserved=0)

        self.assert_payment_status(order_id, "REFUNDED")

    def test_recovery_during_rabbitmq_outage(self):
        self.create_inventory_item()

        self.addCleanup(self.start_services, "payment-service", "rabbitmq")

        self.stop_services("rabbitmq", "payment-service")

        order_status = self.place_order()

        self.assertEqual(order_status.status_code, 503, order_status.text)

        error_detail = order_status.json()["detail"]
        self.assertEqual(error_detail["status"], "PAYMENT_UNKNOWN")
        order_id = error_detail["order_id"]

        self.assert_inventory(available=10, reserved=5)

        self.start_services("payment-service")

        self.create_payment(order_id)

        self.assert_order_status(order_id, "PAYMENT_UNKNOWN")

        self.assert_payment_status(order_id, "SUCCEEDED")

        self.assert_inventory(available=10, reserved=5)

        self.start_services("rabbitmq")

        self.assertTrue(
            self.wait_for_order_status(order_id, "FAILED"),
            f"Order {order_id} did not reach FAILED before timeout",
        )

        self.assert_inventory(available=10, reserved=0)

        self.assert_payment_status(order_id, "REFUNDED")


if __name__ == "__main__":
    unittest.main()
