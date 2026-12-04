"""End-to-end integration tests for SmartCanteen full-stack workflows."""

import os
import tempfile
import unittest
from pathlib import Path

from app import create_app
from database import get_connection, init_db, today_str


class SmartCanteenTestCase(unittest.TestCase):
    """Verify student, payment, slot-capacity, owner QR, and admin APIs against SQLite."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test_smartcanteen.db"
        os.environ["SMARTCANTEEN_DB_PATH"] = str(self.db_path)
        self.app = create_app(db_path=str(self.db_path), seed=True)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        os.environ.pop("SMARTCANTEEN_DB_PATH", None)
        self.tmp_dir.cleanup()

    def _login_owner(self):
        return self.client.post(
            "/api/owner/login",
            json={"username": "owner", "password": "owner123"},
        )

    def _login_admin(self):
        return self.client.post(
            "/api/admin/login",
            json={"username": "admin", "password": "admin123"},
        )

    def test_public_pages_render_without_student_login(self):
        for route in ["/", "/menu", "/cart", "/checkout", "/order-tracking", "/owner", "/admin"]:
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 200, f"Failed on {route}")

        home = self.client.get("/").get_data(as_text=True)
        self.assertIn("+91 63047 64326", home)
        self.assertNotIn("+91 98480 12345", home)
        checkout = self.client.get("/checkout").get_data(as_text=True)
        self.assertIn("Pay by UPI QR", checkout)
        self.assertIn("Canteen staff will confirm payment", checkout)

    def test_menu_categories_search_and_filters(self):
        cat_res = self.client.get("/api/categories")
        self.assertEqual(cat_res.status_code, 200)
        cats = cat_res.get_json()["categories"]
        self.assertEqual(len(cats), 4)

        lunch_res = self.client.get("/api/menu?category=afternoon-lunch&food_type=Non-Veg")
        items = lunch_res.get_json()["items"]
        self.assertTrue(any("Chicken Biryani" in i["name"] for i in items))

    def test_real_upi_qr_requires_staff_confirmation(self):
        menu = self.client.get("/api/menu?availability=Available").get_json()["items"]
        biryani = next(i for i in menu if "Chicken Biryani" in i["name"])
        slots = self.client.get(f"/api/slots?date={today_str()}").get_json()["slots"]
        open_slot = next(s for s in slots if not s["is_full"])

        # Place group UPI order
        order_res = self.client.post(
            "/api/orders",
            json={
                "student_name": "Kiran Sai",
                "roll_number": "23221A0512",
                "department": "CSE",
                "class_section": "III-A",
                "contact_number": "9876543210",
                "pickup_date": today_str(),
                "slot_id": open_slot["id"],
                "payment_method": "UPI",
                "is_group_order": True,
                "group_name": "CSE Bench 1",
                "group_members": ["Kiran", "Ravi"],
                "items": [{"food_item_id": biryani["id"], "quantity": 2, "member_label": "Kiran & Ravi"}],
            },
        )
        self.assertEqual(order_res.status_code, 201)
        od = order_res.get_json()
        self.assertEqual(od["payment_status"], "Pending")  # Never falsely marked Paid before verify!
        upi = od["upi_session"]
        self.assertEqual(upi["gateway_mode"], "MANUAL_UPI")
        self.assertEqual(upi["upi_qr_url"], "/static/images/upi-payment-qr.png")
        self.assertEqual(upi["merchant_vpa"], "6304764326@ybl")
        qr_response = self.client.get(upi["upi_qr_url"])
        self.assertEqual(qr_response.status_code, 200)
        self.assertTrue(qr_response.mimetype == "image/png")
        qr_response.close()

        simulated_payment = self.client.post(
            "/api/payment/upi/verify",
            json={
                "order_uid": od["order_uid"],
                "gateway_order_id": upi["gateway_order_id"],
                "amount": upi["amount"],
                "outcome": "success",
            },
        )
        self.assertEqual(simulated_payment.status_code, 410)

        # Reject UPI PIN transmission
        pin_res = self.client.post(
            "/api/payment/upi/verify",
            json={"upi_pin": "1234"},
        )
        self.assertEqual(pin_res.status_code, 400)

        confirm_url = f"/api/owner/orders/{od['order_uid']}/confirm-upi"
        self.assertEqual(self.client.post(confirm_url).status_code, 401)
        self.assertEqual(
            self.client.get(f"/api/orders/{od['order_uid']}").get_json()["order"]["payment_status"],
            "Pending",
        )

        self._login_owner()
        ok_res = self.client.post(confirm_url)
        self.assertEqual(ok_res.status_code, 200)
        self.assertEqual(ok_res.get_json()["payment_status"], "Paid")

        detail = self.client.get(f"/api/orders/{od['order_uid']}").get_json()
        self.assertEqual(detail["order"]["payment_status"], "Paid")
        self.assertEqual(detail["payment"]["gateway_mode"], "MANUAL_UPI")
        self.assertEqual(detail["payment"]["verified_by"], "owner")
        self.assertTrue(detail["qr_image"].startswith("data:image/png;base64,"))

    def test_existing_test_upi_settings_migrate_to_manual_qr(self):
        conn = get_connection(self.db_path)
        conn.execute(
            "UPDATE system_settings SET setting_value = 'smartcanteen.bvc@oksbi' WHERE setting_key = 'merchant_upi_vpa'"
        )
        conn.execute(
            "UPDATE system_settings SET setting_value = 'TEST_MODE' WHERE setting_key = 'payment_gateway_mode'"
        )
        conn.commit()
        conn.close()

        init_db(self.db_path, seed=True)

        conn = get_connection(self.db_path)
        settings = {
            row["setting_key"]: row["setting_value"]
            for row in conn.execute(
                "SELECT setting_key, setting_value FROM system_settings"
            ).fetchall()
        }
        conn.close()
        self.assertEqual(settings["merchant_upi_vpa"], "6304764326@ybl")
        self.assertEqual(settings["payment_gateway_mode"], "MANUAL_UPI")

    def test_slot_capacity_blocks_overbooking_and_suggests_alternative(self):
        # Set slot #1 capacity to 1 for test date
        future_date = "2026-12-30"
        conn = get_connection(self.db_path)
        slot_id = conn.execute("SELECT id FROM pickup_slots ORDER BY start_time LIMIT 1").fetchone()["id"]
        conn.execute("UPDATE pickup_slots SET max_capacity = 1 WHERE id = ?", (slot_id,))
        item_id = conn.execute("SELECT id FROM food_items WHERE availability_status = 'Available' LIMIT 1").fetchone()["id"]
        conn.commit()
        conn.close()

        payload = {
            "student_name": "Student One",
            "roll_number": "23221A0501",
            "department": "CSE",
            "class_section": "III-A",
            "contact_number": "9876543210",
            "pickup_date": future_date,
            "slot_id": slot_id,
            "payment_method": "Cash",
            "items": [{"food_item_id": item_id, "quantity": 1}],
        }
        r1 = self.client.post("/api/orders", json=payload)
        self.assertEqual(r1.status_code, 201)

        # Second order in same full slot should return 409 SLOT_FULL with suggestion
        payload["roll_number"] = "23221A0502"
        r2 = self.client.post("/api/orders", json=payload)
        self.assertEqual(r2.status_code, 409)
        body = r2.get_json()
        self.assertEqual(body["code"], "SLOT_FULL")
        self.assertIsNotNone(body["suggested_slot"])

    def test_owner_workflow_qr_verification_cancellation_and_feedback(self):
        # Owner endpoints require login
        unauth = self.client.get("/api/owner/dashboard")
        self.assertEqual(unauth.status_code, 401)

        menu = self.client.get("/api/menu?availability=Available").get_json()["items"]
        dosa = menu[0]
        slots = self.client.get(f"/api/slots?date={today_str()}").get_json()["slots"]
        open_slot = next(s for s in slots if not s["is_full"])

        # Place Cash order
        r_order = self.client.post(
            "/api/orders",
            json={
                "student_name": "Ananya Rao",
                "roll_number": "23221A0415",
                "department": "ECE",
                "class_section": "III-B",
                "contact_number": "9123456789",
                "pickup_date": today_str(),
                "slot_id": open_slot["id"],
                "payment_method": "Cash",
                "items": [{"food_item_id": dosa["id"], "quantity": 1}],
            },
        )
        self.assertEqual(r_order.status_code, 201)
        uid = r_order.get_json()["order_uid"]

        # Feedback blocked before collection
        fb_early = self.client.post(f"/api/orders/{uid}/feedback", json={"rating": 5})
        self.assertEqual(fb_early.status_code, 400)

        # Login as owner and advance order
        self.assertEqual(self._login_owner().status_code, 200)
        self.assertEqual(
            self.client.patch(f"/api/owner/orders/{uid}/status", json={"status": "Order Accepted"}).status_code,
            200,
        )
        self.assertEqual(
            self.client.patch(f"/api/owner/orders/{uid}/status", json={"status": "Preparing"}).status_code,
            200,
        )

        # Student cannot cancel once Preparing starts
        cancel_late = self.client.post(f"/api/orders/{uid}/cancel", json={"reason": "Changed mind"})
        self.assertEqual(cancel_late.status_code, 400)

        self.assertEqual(
            self.client.patch(f"/api/owner/orders/{uid}/status", json={"status": "Ready for Pickup"}).status_code,
            200,
        )

        # QR verification requires cash confirmation first if unpaid Cash
        detail = self.client.get(f"/api/orders/{uid}").get_json()
        qr_payload = detail["qr_payload"]
        qr_need_cash = self.client.post("/api/owner/verify-qr", json={"qr_payload": qr_payload, "confirm_cash": False})
        self.assertEqual(qr_need_cash.status_code, 402)

        qr_ok = self.client.post("/api/owner/verify-qr", json={"qr_payload": qr_payload, "confirm_cash": True})
        self.assertEqual(qr_ok.status_code, 200)
        self.assertEqual(qr_ok.get_json()["order"]["order_status"], "Collected")
        self.assertEqual(qr_ok.get_json()["order"]["payment_status"], "Paid")

        # Feedback allowed now
        fb_ok = self.client.post(
            f"/api/orders/{uid}/feedback",
            json={"rating": 5, "food_rating": 5, "speed_rating": 5, "comment": "Hot & fast!"},
        )
        self.assertEqual(fb_ok.status_code, 201)

    def test_admin_analytics_reports_categories_staff_and_settings(self):
        self.assertEqual(self.client.get("/api/admin/analytics").status_code, 401)
        self.assertEqual(self._login_admin().status_code, 200)

        ana = self.client.get("/api/admin/analytics")
        self.assertEqual(ana.status_code, 200)
        self.assertGreater(ana.get_json()["kpis"]["total_orders"], 0)

        csv_res = self.client.get("/api/admin/reports/export")
        self.assertEqual(csv_res.status_code, 200)
        self.assertIn("Order ID", csv_res.get_data(as_text=True))

        # Add & delete category
        cat_add = self.client.post("/api/admin/categories", json={"name": "Fresh Juices", "icon": "🧃"})
        self.assertEqual(cat_add.status_code, 201)
        cat_id = cat_add.get_json()["id"]
        self.assertEqual(self.client.delete(f"/api/admin/categories/{cat_id}").status_code, 200)

        # Update settings
        set_res = self.client.put("/api/admin/settings", json={"settings": {"canteen_name": "SmartCanteen BVC Pro"}})
        self.assertEqual(set_res.status_code, 200)


if __name__ == "__main__":
    unittest.main()
