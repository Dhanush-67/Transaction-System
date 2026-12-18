import unittest
import httpx
import random

ORDER_SERVICE_URL = "http://localhost:8001"
INVENTORY_SERVICE_URL = "http://localhost:8002"
PAYMENT_SERVICE_URL = "http://localhost:8003"


class TransactionFlowTest(unittest.TestCase):

    def setUp(self):
        self.product_id = random.randint(1, 2_000_000_000)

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




if __name__ == "__main__":
    unittest.main()