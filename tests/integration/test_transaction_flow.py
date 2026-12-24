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

    def test_successful_order(self):

        inventory_response = httpx.post(f"{INVENTORY_SERVICE_URL}/items",json={"product_id": self.product_id, "quantity": 10})
        self.assertEqual(inventory_response.status_code, 201)

        order_status = httpx.post(f"{ORDER_SERVICE_URL}/orders", json={ 
            "customer_id": 1,
            "amount": 25.0,
            "item": {
                    "product_id": self.product_id,
                    "quantity": 5
                }
        })

        self.assertEqual(
            order_status.status_code,
            201,
            order_status.text
            )
        self.assertEqual(order_status.json()["status"], "COMPLETED")

        double_check_order_status = httpx.get(f"{ORDER_SERVICE_URL}/orders/{order_status.json()['order_id']}")
        self.assertEqual(double_check_order_status.status_code, 200)
        self.assertEqual(double_check_order_status.json()["status"], "COMPLETED")

        order_id = order_status.json()["order_id"]

        payment_status = httpx.get(
            f"{PAYMENT_SERVICE_URL}/payments/by-order/{order_id}"
        )
        self.assertEqual(payment_status.status_code, 200, payment_status.text)
        self.assertEqual(payment_status.json()["status"], "SUCCEEDED")


        inventory_status = httpx.get(f"{INVENTORY_SERVICE_URL}/items/{self.product_id}")
        self.assertEqual(inventory_status.status_code, 200)
        self.assertEqual(inventory_status.json()["available_quantity"], 5)
        self.assertEqual(inventory_status.json()["reserved_quantity"], 0)

    def test_automatic_payment_recovery(self):
        inventory_response = httpx.post(f"{INVENTORY_SERVICE_URL}/items",json={"product_id": self.product_id, "quantity": 10})
        self.assertEqual(inventory_response.status_code, 201)

        self.addCleanup(
            subprocess.run,
            [
                "docker", "compose", "up", "-d",
                "--wait", "--wait-timeout", "120",
                "payment-service"
            ],
            check=True
        )

        subprocess.run(["docker", "compose", "stop", "payment-service"], check=True)

        order_status = httpx.post(f"{ORDER_SERVICE_URL}/orders", json={ 
            "customer_id": 1,
            "amount": 25.0,
            "item": {
                    "product_id": self.product_id,
                    "quantity": 5
                }
        })

        self.assertEqual(
            order_status.status_code,
            503,
            order_status.text
            )

        error_detail = order_status.json()["detail"]
        self.assertEqual(error_detail["status"], "PAYMENT_UNKNOWN")
        order_id = error_detail["order_id"]

        inventory_status = httpx.get(f"{INVENTORY_SERVICE_URL}/items/{self.product_id}")
        self.assertEqual(inventory_status.status_code, 200)
        self.assertEqual(inventory_status.json()["available_quantity"], 10)
        self.assertEqual(inventory_status.json()["reserved_quantity"], 5)

        subprocess.run(
            [
                "docker", "compose", "up", "-d",
                "--wait", "--wait-timeout", "120",
                "payment-service"
            ],
            check=True
        )

        create_payment_response = httpx.post(f"{PAYMENT_SERVICE_URL}/payments", json={
            "order_id": order_id,
            "amount": 25.0
        })
        self.assertEqual(create_payment_response.status_code, 201)

        self.assertTrue(self.wait_for_order_status(order_id, "FAILED"), f"Order {order_id} did not reach FAILED before timeout")

        inventory_status = httpx.get(f"{INVENTORY_SERVICE_URL}/items/{self.product_id}")
        self.assertEqual(inventory_status.status_code, 200)
        self.assertEqual(inventory_status.json()["available_quantity"], 10)
        self.assertEqual(inventory_status.json()["reserved_quantity"], 0)

        payment_status = httpx.get(
            f"{PAYMENT_SERVICE_URL}/payments/by-order/{order_id}"
        )
        self.assertEqual(payment_status.status_code, 200, payment_status.text)
        self.assertEqual(payment_status.json()["status"], "REFUNDED")

    def test_recovery_during_rabbitmq_outage(self):
        inventory_response = httpx.post(f"{INVENTORY_SERVICE_URL}/items",json={"product_id": self.product_id, "quantity": 10})
        self.assertEqual(inventory_response.status_code, 201)

        self.addCleanup(
            subprocess.run,
            [
                "docker", "compose", "up", "-d",
                "--wait", "--wait-timeout", "120",
                "payment-service", "rabbitmq",
            ],
            check=True,
        )

        subprocess.run(
            ["docker", "compose", "stop", "rabbitmq", "payment-service"],
            check=True
        )

        order_status = httpx.post(f"{ORDER_SERVICE_URL}/orders", json={ 
            "customer_id": 1,
            "amount": 25.0,
            "item": {
                    "product_id": self.product_id,
                    "quantity": 5
                }
        })

        self.assertEqual(
            order_status.status_code,
            503,
            order_status.text
        )

        error_detail = order_status.json()["detail"]
        self.assertEqual(error_detail["status"], "PAYMENT_UNKNOWN")
        order_id = error_detail["order_id"]

        inventory_status = httpx.get(f"{INVENTORY_SERVICE_URL}/items/{self.product_id}")
        self.assertEqual(inventory_status.status_code, 200)
        self.assertEqual(inventory_status.json()["available_quantity"], 10)
        self.assertEqual(inventory_status.json()["reserved_quantity"], 5)

        subprocess.run(
            [
                "docker", "compose", "up", "-d",
                "--wait", "--wait-timeout", "120",
                "payment-service"
            ],
            check=True,
        )

        create_payment_response = httpx.post(f"{PAYMENT_SERVICE_URL}/payments", json={
            "order_id": order_id,
            "amount": 25.0
        })
        self.assertEqual(create_payment_response.status_code, 201)

        order_status = httpx.get(
            f"{ORDER_SERVICE_URL}/orders/{order_id}"
        )
        self.assertEqual(order_status.status_code, 200)
        self.assertEqual(order_status.json()["status"], "PAYMENT_UNKNOWN")

        payment_status = httpx.get(
            f"{PAYMENT_SERVICE_URL}/payments/by-order/{order_id}"
        )
        self.assertEqual(payment_status.status_code, 200)
        self.assertEqual(payment_status.json()["status"], "SUCCEEDED")

        inventory_status = httpx.get(
            f"{INVENTORY_SERVICE_URL}/items/{self.product_id}"
        )
        self.assertEqual(inventory_status.status_code, 200)
        self.assertEqual(inventory_status.json()["available_quantity"], 10)
        self.assertEqual(inventory_status.json()["reserved_quantity"], 5)

        subprocess.run(
            [
                "docker", "compose", "up", "-d",
                "--wait", "--wait-timeout", "120",
                "rabbitmq"
            ],
            check=True
        )

        self.assertTrue(self.wait_for_order_status(order_id, "FAILED"), f"Order {order_id} did not reach FAILED before timeout")

        inventory_status = httpx.get(f"{INVENTORY_SERVICE_URL}/items/{self.product_id}")
        self.assertEqual(inventory_status.status_code, 200)
        self.assertEqual(inventory_status.json()["available_quantity"], 10)
        self.assertEqual(inventory_status.json()["reserved_quantity"], 0)

        payment_status = httpx.get(
            f"{PAYMENT_SERVICE_URL}/payments/by-order/{order_id}"
        )
        self.assertEqual(payment_status.status_code, 200, payment_status.text)
        self.assertEqual(payment_status.json()["status"], "REFUNDED")


if __name__ == "__main__":
    unittest.main()