"""UPI (test-mode) and payment verification routes for SmartCanteen."""

import re
import secrets
from flask import Blueprint, jsonify, request

from database import get_connection, now_iso
from utils import create_notification, generate_qr_base64, get_settings_dict

payment_bp = Blueprint("payment", __name__)


def _mask_vpa(vpa: str) -> str:
    """Mask a UPI VPA safely; never store UPI PINs or sensitive credentials."""
    clean = (vpa or "").strip()
    if "@" not in clean:
        return "student***@upi"
    user, bank = clean.split("@", 1)
    prefix = user[:2] if len(user) >= 2 else user[:1]
    return f"{prefix}***@{bank}"


@payment_bp.route("/api/payment/upi/initiate", methods=["POST"])
def api_initiate_upi():
    """Initiate or refresh a test-mode UPI payment session for an existing pending order."""
    data = request.get_json(silent=True) or {}
    order_uid = (data.get("order_uid") or "").strip().upper()
    if not order_uid:
        return jsonify({"ok": False, "error": "order_uid is required."}), 400

    conn = get_connection()
    try:
        order = conn.execute(
            "SELECT * FROM orders WHERE UPPER(order_uid) = ?", (order_uid,)
        ).fetchone()
        if not order:
            return jsonify({"ok": False, "error": "Order not found."}), 404
        if order["order_status"] == "Cancelled":
            return jsonify({"ok": False, "error": "Cannot pay for a cancelled order."}), 400
        if order["payment_method"] != "UPI":
            return jsonify({"ok": False, "error": "Order payment method is Cash, not UPI."}), 400
        if order["payment_status"] == "Paid":
            return jsonify({"ok": False, "error": "Order is already paid."}), 400

        settings = get_settings_dict(conn)
        gateway_order_id = f"PAY-TEST-{secrets.token_hex(4).upper()}"
        challenge_token = secrets.token_urlsafe(18)
        ts = now_iso()

        conn.execute(
            """INSERT INTO payments (
                   order_id, order_uid, payment_method, amount, gateway_mode, gateway_order_id,
                   verification_challenge, status, created_at
               ) VALUES (?, ?, 'UPI', ?, 'TEST_UPI_GATEWAY', ?, ?, 'Initiated', ?)""",
            (
                order["id"],
                order["order_uid"],
                order["total_amount"],
                gateway_order_id,
                challenge_token,
                ts,
            ),
        )
        conn.execute(
            "UPDATE orders SET payment_status = 'Pending', updated_at = ? WHERE id = ?",
            (ts, order["id"]),
        )
        conn.commit()

        merchant_vpa = settings.get("merchant_upi_vpa", "smartcanteen.bvc@oksbi")
        merchant_name = settings.get("merchant_name", "BVC SmartCanteen")
        amount = float(order["total_amount"])
        upi_uri = (
            f"upi://pay?pa={merchant_vpa}&pn={merchant_name.replace(' ', '%20')}"
            f"&am={amount:.2f}&cu=INR&tr={gateway_order_id}&tn=Order%20{order['order_uid']}"
        )

        return jsonify(
            {
                "ok": True,
                "upi_session": {
                    "gateway_order_id": gateway_order_id,
                    "test_auth_token": challenge_token,
                    "amount": amount,
                    "merchant_vpa": merchant_vpa,
                    "upi_uri": upi_uri,
                    "upi_qr_base64": generate_qr_base64(upi_uri),
                    "gateway_mode": "TEST_MODE",
                },
            }
        )
    finally:
        conn.close()


@payment_bp.route("/api/payment/upi/verify", methods=["POST"])
def api_verify_upi():
    """Verify a test-mode UPI payment through the backend before marking Paid."""
    data = request.get_json(silent=True) or {}
    order_uid = (data.get("order_uid") or "").strip().upper()
    gateway_order_id = (data.get("gateway_order_id") or "").strip()
    test_auth_token = (data.get("test_auth_token") or "").strip()
    outcome = (data.get("outcome") or "success").strip().lower()
    payer_vpa = (data.get("payer_vpa") or "").strip()

    # Explicitly forbid receiving or storing UPI PINs
    if "upi_pin" in data or "pin" in data:
        return jsonify(
            {
                "ok": False,
                "error": "Security policy: never transmit or store UPI PINs.",
            }
        ), 400

    try:
        submitted_amount = round(float(data.get("amount", -1)), 2)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Invalid payment amount."}), 400

    if not order_uid or not gateway_order_id or not test_auth_token:
        return jsonify(
            {
                "ok": False,
                "error": "Missing payment verification fields (order_uid, gateway_order_id, test_auth_token).",
            }
        ), 400

    if payer_vpa and not re.fullmatch(r"[a-zA-Z0-9.\-_]{2,40}@[a-zA-Z]{2,20}", payer_vpa):
        return jsonify({"ok": False, "error": "Invalid UPI ID format (e.g. name@oksbi)."}), 400

    conn = get_connection()
    try:
        payment = conn.execute(
            """SELECT * FROM payments
               WHERE UPPER(order_uid) = ? AND gateway_order_id = ?""",
            (order_uid, gateway_order_id),
        ).fetchone()
        if not payment:
            return jsonify({"ok": False, "error": "Payment session not found."}), 404

        if payment["status"] != "Initiated":
            return jsonify(
                {
                    "ok": False,
                    "error": f"Payment session already processed with status '{payment['status']}'.",
                }
            ), 400

        stored_challenge = payment["verification_challenge"] or ""
        if not stored_challenge or not secrets.compare_digest(test_auth_token, stored_challenge):
            return jsonify(
                {
                    "ok": False,
                    "error": "Payment verification signature mismatch. Payment not confirmed.",
                }
            ), 403

        expected_amount = round(float(payment["amount"]), 2)
        if submitted_amount != expected_amount:
            return jsonify(
                {
                    "ok": False,
                    "error": f"Amount mismatch: expected ₹{expected_amount:.2f}, got ₹{submitted_amount:.2f}.",
                }
            ), 400

        ts = now_iso()
        masked_vpa = _mask_vpa(payer_vpa)

        if outcome == "fail":
            conn.execute(
                """UPDATE payments
                   SET status = 'Failed', payer_vpa_masked = ?, verified_by = 'TEST_UPI_GATEWAY', verified_at = ?
                   WHERE id = ?""",
                (masked_vpa, ts, payment["id"]),
            )
            conn.execute(
                "UPDATE orders SET payment_status = 'Failed', updated_at = ? WHERE id = ?",
                (ts, payment["order_id"]),
            )
            create_notification(
                conn,
                payment["order_id"],
                payment["order_uid"],
                "student",
                "UPI Payment Failed",
                f"Test UPI payment for {payment['order_uid']} failed. You can retry payment on the tracking page.",
                "Payment Failed",
            )
            conn.commit()
            return jsonify(
                {
                    "ok": False,
                    "payment_status": "Failed",
                    "error": "UPI payment was declined by test gateway. Please retry.",
                }
            ), 402

        if outcome != "success":
            return jsonify({"ok": False, "error": "Invalid verification outcome."}), 400

        txn_ref = f"UPI{secrets.token_hex(6).upper()}"
        conn.execute(
            """UPDATE payments
               SET status = 'Verified', transaction_ref = ?, payer_vpa_masked = ?,
                   verified_by = 'TEST_UPI_GATEWAY', verified_at = ?
               WHERE id = ?""",
            (txn_ref, masked_vpa, ts, payment["id"]),
        )
        conn.execute(
            "UPDATE orders SET payment_status = 'Paid', updated_at = ? WHERE id = ?",
            (ts, payment["order_id"]),
        )
        create_notification(
            conn,
            payment["order_id"],
            payment["order_uid"],
            "student",
            "UPI Payment Verified!",
            f"₹{expected_amount:.2f} verified for order {payment['order_uid']} (Ref: {txn_ref}).",
            "Payment Verified",
        )
        conn.commit()
        return jsonify(
            {
                "ok": True,
                "payment_status": "Paid",
                "transaction_ref": txn_ref,
                "order_uid": payment["order_uid"],
                "message": "UPI payment verified successfully.",
            }
        )
    finally:
        conn.close()
