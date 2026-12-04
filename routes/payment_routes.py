"""Manual UPI payment routes for SmartCanteen."""

import secrets
from flask import Blueprint, jsonify, request

from database import get_connection, now_iso
from utils import get_settings_dict

payment_bp = Blueprint("payment", __name__)


@payment_bp.route("/api/payment/upi/initiate", methods=["POST"])
def api_initiate_upi():
    """Return the static UPI QR for an existing unpaid order."""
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
        gateway_order_id = f"PAY-MANUAL-{secrets.token_hex(4).upper()}"
        ts = now_iso()

        conn.execute(
            """INSERT INTO payments (
                   order_id, order_uid, payment_method, amount, gateway_mode, gateway_order_id,
                   status, created_at
               ) VALUES (?, ?, 'UPI', ?, 'MANUAL_UPI', ?, 'Initiated', ?)""",
            (
                order["id"],
                order["order_uid"],
                order["total_amount"],
                gateway_order_id,
                ts,
            ),
        )
        conn.execute(
            "UPDATE orders SET payment_status = 'Pending', updated_at = ? WHERE id = ?",
            (ts, order["id"]),
        )
        conn.commit()

        merchant_vpa = settings.get("merchant_upi_vpa", "")

        return jsonify(
            {
                "ok": True,
                "upi_session": {
                    "gateway_order_id": gateway_order_id,
                    "amount": float(order["total_amount"]),
                    "merchant_vpa": merchant_vpa,
                    "upi_qr_url": "/static/images/upi-payment-qr.png",
                    "gateway_mode": "MANUAL_UPI",
                },
            }
        )
    finally:
        conn.close()


@payment_bp.route("/api/payment/upi/verify", methods=["POST"])
def api_verify_upi():
    """Reject simulated verification; staff must confirm receipt of real transfers."""
    data = request.get_json(silent=True) or {}

    if "upi_pin" in data or "pin" in data:
        return jsonify(
            {
                "ok": False,
                "error": "Security policy: never transmit or store UPI PINs.",
            }
        ), 400

    return jsonify(
        {
            "ok": False,
            "error": "UPI transfers are marked Paid only after canteen staff confirms receipt.",
        }
    ), 410
