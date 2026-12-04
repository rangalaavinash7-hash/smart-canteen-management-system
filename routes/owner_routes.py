"""Canteen Owner & Kitchen Staff dashboard pages and management REST APIs."""

import json
import re
import secrets
from pathlib import Path
from flask import Blueprint, jsonify, render_template, request, session
from PIL import Image, ImageOps
from werkzeug.security import check_password_hash

from database import get_connection, now_iso, today_str
from utils import (
    create_notification,
    get_settings_dict,
    get_slots_with_availability,
    rows_to_list,
    staff_required,
)

owner_bp = Blueprint("owner", __name__)

VALID_TRANSITIONS = {
    "Order Placed": {"Order Accepted", "Cancelled"},
    "Order Accepted": {"Preparing", "Cancelled"},
    "Preparing": {"Ready for Pickup"},
    "Ready for Pickup": {"Collected"},
    "Collected": set(),
    "Cancelled": set(),
}

STATUS_NOTIFICATIONS = {
    "Order Accepted": ("Order Accepted!", "Your order has been accepted by the canteen kitchen."),
    "Preparing": ("Food Preparation Started", "The kitchen has started preparing your fresh meal!"),
    "Ready for Pickup": ("Food Ready for Pickup!", "Your order is hot and ready at the SmartCanteen counter. Show your QR pass!"),
    "Collected": ("Order Collected", "Thank you! Your order has been marked as collected. Enjoy your meal!"),
    "Cancelled": ("Order Cancelled by Canteen", "Your order was cancelled by the canteen staff."),
}


@owner_bp.route("/owner")
@owner_bp.route("/owner/login")
def owner_dashboard_page():
    """Render the Canteen Owner & Kitchen Dashboard."""
    settings = get_settings_dict()
    return render_template(
        "owner_dashboard.html",
        settings=settings,
        staff_user=session.get("staff_user") or session.get("admin_user"),
    )


@owner_bp.route("/api/owner/login", methods=["POST"])
def api_owner_login():
    """Authenticate canteen owner or kitchen staff."""
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""

    if not username or not password:
        return jsonify({"ok": False, "error": "Username and password are required."}), 400

    conn = get_connection()
    try:
        staff = conn.execute(
            "SELECT * FROM staff_accounts WHERE username = ? AND is_active = 1",
            (username,),
        ).fetchone()
        if not staff or not check_password_hash(staff["password_hash"], password):
            return jsonify({"ok": False, "error": "Invalid staff credentials."}), 401

        conn.execute(
            "UPDATE staff_accounts SET last_login = ? WHERE id = ?",
            (now_iso(), staff["id"]),
        )
        conn.commit()
        user_info = {
            "id": staff["id"],
            "username": staff["username"],
            "full_name": staff["full_name"],
            "role": staff["role"],
        }
        session["staff_user"] = user_info
        return jsonify({"ok": True, "user": user_info})
    finally:
        conn.close()


@owner_bp.route("/api/owner/logout", methods=["POST"])
def api_owner_logout():
    """Sign out of the staff session."""
    session.pop("staff_user", None)
    return jsonify({"ok": True})


@owner_bp.route("/api/owner/session", methods=["GET"])
def api_owner_session():
    """Return current authenticated staff/admin user if logged in."""
    user = session.get("staff_user") or session.get("admin_user")
    return jsonify({"ok": True, "authenticated": bool(user), "user": user})


@owner_bp.route("/api/owner/dashboard", methods=["GET"])
@staff_required
def api_owner_dashboard():
    """Return live overview KPIs, active orders grouped cleanly, and recent owner alerts."""
    target_date = (request.args.get("date") or today_str()).strip()
    conn = get_connection()
    try:
        orders = _fetch_orders_with_items(conn, date_filter=target_date)

        counts = {
            "Order Placed": 0,
            "Order Accepted": 0,
            "Preparing": 0,
            "Ready for Pickup": 0,
            "Collected": 0,
            "Cancelled": 0,
        }
        daily_sales = 0.0
        for od in orders:
            st = od["order_status"]
            if st in counts:
                counts[st] += 1
            if st != "Cancelled" and od["payment_status"] != "Failed":
                daily_sales = round(daily_sales + float(od["total_amount"]), 2)

        slots = get_slots_with_availability(conn, target_date)
        notifications = rows_to_list(
            conn.execute(
                """SELECT * FROM notifications
                   WHERE recipient_type = 'owner'
                   ORDER BY id DESC LIMIT 15"""
            ).fetchall()
        )
        demand = rows_to_list(
            conn.execute(
                """SELECT oi.item_name, SUM(oi.quantity) AS total_qty, SUM(oi.line_total) AS total_sales
                   FROM order_items oi
                   JOIN orders o ON o.id = oi.order_id
                   WHERE o.pickup_date = ? AND o.order_status != 'Cancelled'
                   GROUP BY oi.item_name
                   ORDER BY total_qty DESC
                   LIMIT 6""",
                (target_date,),
            ).fetchall()
        )

        return jsonify(
            {
                "ok": True,
                "date": target_date,
                "summary": {
                    "daily_orders": len(orders),
                    "daily_sales": daily_sales,
                    "new_orders": counts["Order Placed"],
                    "accepted_orders": counts["Order Accepted"],
                    "preparing_orders": counts["Preparing"],
                    "ready_orders": counts["Ready for Pickup"],
                    "completed_orders": counts["Collected"],
                    "cancelled_orders": counts["Cancelled"],
                },
                "orders": orders,
                "slots": slots,
                "notifications": notifications,
                "top_demand": demand,
            }
        )
    finally:
        conn.close()


@owner_bp.route("/api/owner/orders", methods=["GET"])
@staff_required
def api_owner_orders():
    """List orders with optional status, date, and search filters."""
    status = (request.args.get("status") or "").strip()
    date_filter = (request.args.get("date") or "").strip()
    search = (request.args.get("search") or "").strip()
    conn = get_connection()
    try:
        orders = _fetch_orders_with_items(
            conn,
            date_filter=date_filter or None,
            status_filter=status or None,
            search_filter=search or None,
        )
        return jsonify({"ok": True, "orders": orders})
    finally:
        conn.close()


@owner_bp.route("/api/owner/orders/<order_uid>/status", methods=["PATCH"])
@staff_required
def api_owner_update_order_status(order_uid: str):
    """Transition an order through kitchen workflow stages."""
    data = request.get_json(silent=True) or {}
    new_status = (data.get("status") or "").strip()
    cancel_reason = (data.get("reason") or "Rejected by canteen staff").strip()[:200]

    conn = get_connection()
    try:
        order = conn.execute(
            "SELECT * FROM orders WHERE UPPER(order_uid) = ?",
            (order_uid.strip().upper(),),
        ).fetchone()
        if not order:
            return jsonify({"ok": False, "error": "Order not found."}), 404

        current = order["order_status"]
        allowed = VALID_TRANSITIONS.get(current, set())
        if new_status not in allowed:
            return jsonify(
                {
                    "ok": False,
                    "error": f"Invalid status transition from '{current}' to '{new_status}'.",
                }
            ), 400

        ts = now_iso()
        if new_status == "Cancelled":
            new_pay_status = "Refunded" if order["payment_status"] == "Paid" else order["payment_status"]
            conn.execute(
                """UPDATE orders
                   SET order_status = 'Cancelled', payment_status = ?, cancel_reason = ?, updated_at = ?
                   WHERE id = ?""",
                (new_pay_status, cancel_reason, ts, order["id"]),
            )
        else:
            conn.execute(
                "UPDATE orders SET order_status = ?, updated_at = ? WHERE id = ?",
                (new_status, ts, order["id"]),
            )

        title, base_msg = STATUS_NOTIFICATIONS[new_status]
        msg = f"Order {order['order_uid']} (Token {order['token_number']}): {base_msg}"
        if new_status == "Cancelled" and cancel_reason:
            msg += f" Reason: {cancel_reason}"
        create_notification(
            conn,
            order["id"],
            order["order_uid"],
            "student",
            title,
            msg,
            new_status,
        )
        conn.commit()
        return jsonify({"ok": True, "order_uid": order["order_uid"], "order_status": new_status})
    finally:
        conn.close()


@owner_bp.route("/api/owner/orders/<order_uid>/confirm-cash", methods=["POST"])
@staff_required
def api_owner_confirm_cash(order_uid: str):
    """Confirm cash payment collected at the canteen counter."""
    staff = session.get("staff_user") or session.get("admin_user")
    actor = staff["username"] if staff else "owner"
    conn = get_connection()
    try:
        order = conn.execute(
            "SELECT * FROM orders WHERE UPPER(order_uid) = ?",
            (order_uid.strip().upper(),),
        ).fetchone()
        if not order:
            return jsonify({"ok": False, "error": "Order not found."}), 404
        if order["payment_method"] != "Cash":
            return jsonify({"ok": False, "error": "Only Cash orders can be confirmed via cash collection."}), 400
        if order["payment_status"] == "Paid":
            return jsonify({"ok": True, "message": "Cash payment already confirmed.", "payment_status": "Paid"})

        ts = now_iso()
        conn.execute(
            "UPDATE orders SET payment_status = 'Paid', updated_at = ? WHERE id = ?",
            (ts, order["id"]),
        )
        conn.execute(
            """UPDATE payments
               SET status = 'Collected', transaction_ref = ?, verified_by = ?, verified_at = ?
               WHERE order_id = ?""",
            (f"CASH-{order['token_number']}", actor, ts, order["id"]),
        )
        create_notification(
            conn,
            order["id"],
            order["order_uid"],
            "student",
            "Cash Payment Confirmed",
            f"Cash payment of ₹{order['total_amount']:.2f} confirmed for order {order['order_uid']}.",
            "Payment Confirmed",
        )
        conn.commit()
        return jsonify({"ok": True, "payment_status": "Paid", "message": "Cash collection confirmed."})
    finally:
        conn.close()


@owner_bp.route("/api/owner/orders/<order_uid>/confirm-upi", methods=["POST"])
@staff_required
def api_owner_confirm_upi(order_uid: str):
    """Mark a UPI order paid only after staff confirms the transfer in the bank app."""
    staff = session.get("staff_user") or session.get("admin_user")
    actor = staff["username"] if staff else "owner"
    conn = get_connection()
    try:
        order = conn.execute(
            "SELECT * FROM orders WHERE UPPER(order_uid) = ?",
            (order_uid.strip().upper(),),
        ).fetchone()
        if not order:
            return jsonify({"ok": False, "error": "Order not found."}), 404
        if order["payment_method"] != "UPI":
            return jsonify({"ok": False, "error": "Only UPI orders can be confirmed via UPI transfer."}), 400
        if order["order_status"] == "Cancelled":
            return jsonify({"ok": False, "error": "Cancelled orders cannot be marked paid."}), 400
        if order["payment_status"] == "Paid":
            return jsonify({"ok": True, "message": "UPI payment already confirmed.", "payment_status": "Paid"})

        ts = now_iso()
        payment = conn.execute(
            "SELECT id FROM payments WHERE order_id = ? ORDER BY id DESC LIMIT 1",
            (order["id"],),
        ).fetchone()
        if payment:
            conn.execute(
                """UPDATE payments
                   SET gateway_mode = 'MANUAL_UPI', verification_challenge = NULL,
                       transaction_ref = NULL, status = 'Verified', verified_by = ?, verified_at = ?
                   WHERE id = ?""",
                (actor, ts, payment["id"]),
            )
        else:
            conn.execute(
                """INSERT INTO payments (
                       order_id, order_uid, payment_method, amount, gateway_mode, gateway_order_id,
                       status, verified_by, verified_at, created_at
                   ) VALUES (?, ?, 'UPI', ?, 'MANUAL_UPI', ?, 'Verified', ?, ?, ?)""",
                (
                    order["id"],
                    order["order_uid"],
                    order["total_amount"],
                    f"PAY-MANUAL-{secrets.token_hex(4).upper()}",
                    actor,
                    ts,
                    ts,
                ),
            )
        conn.execute(
            "UPDATE orders SET payment_status = 'Paid', updated_at = ? WHERE id = ?",
            (ts, order["id"]),
        )
        create_notification(
            conn,
            order["id"],
            order["order_uid"],
            "student",
            "UPI Payment Confirmed",
            f"Canteen staff confirmed receipt of UPI payment for order {order['order_uid']}.",
            "Payment Confirmed",
        )
        conn.commit()
        return jsonify({"ok": True, "payment_status": "Paid", "message": "UPI transfer confirmed."})
    finally:
        conn.close()


@owner_bp.route("/api/owner/verify-qr", methods=["POST"])
@staff_required
def api_owner_verify_qr():
    """Verify a student's pickup QR code / token and mark the order as Collected."""
    data = request.get_json(silent=True) or {}
    raw_input = (data.get("qr_payload") or "").strip()
    confirm_cash = bool(data.get("confirm_cash", False))

    if not raw_input:
        return jsonify({"ok": False, "error": "Please scan or enter a QR payload, token, or Order ID."}), 400

    # Parse structured payload SMARTCANTEEN|ORDER:<uid>|TOKEN:<qr_token> or direct string
    extracted_uid = None
    extracted_qr = None
    if "TOKEN:" in raw_input:
        for part in raw_input.split("|"):
            if part.startswith("ORDER:"):
                extracted_uid = part.split(":", 1)[1].strip()
            elif part.startswith("TOKEN:"):
                extracted_qr = part.split(":", 1)[1].strip()

    conn = get_connection()
    try:
        if extracted_qr:
            order = conn.execute(
                "SELECT * FROM orders WHERE UPPER(qr_token) = ?", (extracted_qr.upper(),)
            ).fetchone()
        else:
            needle = (extracted_uid or raw_input).upper()
            order = conn.execute(
                """SELECT * FROM orders
                   WHERE UPPER(qr_token) = ? OR UPPER(order_uid) = ? OR UPPER(token_number) = ?""",
                (needle, needle, needle),
            ).fetchone()

        if not order:
            return jsonify({"ok": False, "error": "Invalid QR code or Order ID. No matching order found."}), 404

        if order["order_status"] == "Cancelled":
            return jsonify({"ok": False, "error": f"Order {order['order_uid']} was cancelled and cannot be collected."}), 400

        if order["order_status"] == "Collected" and order["qr_verified"] == 1:
            return jsonify(
                {
                    "ok": False,
                    "error": f"Order {order['order_uid']} (Token {order['token_number']}) was already verified & collected at {order['qr_verified_at']}.",
                }
            ), 409

        if order["payment_method"] == "UPI" and order["payment_status"] != "Paid":
            return jsonify(
                {
                    "ok": False,
                    "error": f"UPI payment for {order['order_uid']} is '{order['payment_status']}', not Paid. Verify payment first.",
                }
            ), 400

        staff = session.get("staff_user") or session.get("admin_user")
        actor = staff["username"] if staff else "owner"
        ts = now_iso()

        if order["payment_method"] == "Cash" and order["payment_status"] != "Paid":
            if not confirm_cash:
                items = rows_to_list(
                    conn.execute("SELECT * FROM order_items WHERE order_id = ?", (order["id"],)).fetchall()
                )
                return jsonify(
                    {
                        "ok": False,
                        "needs_cash_confirmation": True,
                        "error": f"Collect ₹{order['total_amount']:.2f} cash from {order['student_name']} to complete QR verification.",
                        "order": dict(order),
                        "items": items,
                    }
                ), 402
            conn.execute(
                "UPDATE orders SET payment_status = 'Paid', updated_at = ? WHERE id = ?",
                (ts, order["id"]),
            )
            conn.execute(
                """UPDATE payments
                   SET status = 'Collected', transaction_ref = ?, verified_by = ?, verified_at = ?
                   WHERE order_id = ?""",
                (f"CASH-{order['token_number']}", actor, ts, order["id"]),
            )

        conn.execute(
            """UPDATE orders
               SET order_status = 'Collected', qr_verified = 1, qr_verified_at = ?, updated_at = ?
               WHERE id = ?""",
            (ts, ts, order["id"]),
        )
        create_notification(
            conn,
            order["id"],
            order["order_uid"],
            "student",
            "QR Verified – Order Collected!",
            f"Your QR pass for {order['order_uid']} (Token {order['token_number']}) was verified. Enjoy your meal!",
            "Collected",
        )
        conn.commit()

        items = rows_to_list(
            conn.execute("SELECT * FROM order_items WHERE order_id = ?", (order["id"],)).fetchall()
        )
        updated_order = dict(
            conn.execute("SELECT * FROM orders WHERE id = ?", (order["id"],)).fetchone()
        )
        return jsonify(
            {
                "ok": True,
                "message": f"QR Verified! Order {order['order_uid']} (Token {order['token_number']}) marked as Collected.",
                "order": updated_order,
                "items": items,
            }
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Owner Menu & Pickup Slot Management
# ---------------------------------------------------------------------------

@owner_bp.route("/api/owner/menu", methods=["GET", "POST"])
@staff_required
def api_owner_menu():
    """List all food items or add a new food item."""
    conn = get_connection()
    try:
        if request.method == "GET":
            items = rows_to_list(
                conn.execute(
                    """SELECT f.*, c.name AS category_name
                       FROM food_items f
                       JOIN food_categories c ON c.id = f.category_id
                       ORDER BY c.display_order ASC, f.id DESC"""
                ).fetchall()
            )
            categories = rows_to_list(
                conn.execute("SELECT * FROM food_categories ORDER BY display_order ASC").fetchall()
            )
            return jsonify({"ok": True, "items": items, "categories": categories})

        data = request.get_json(silent=True) or {}
        name = (data.get("name") or "").strip()
        description = (data.get("description") or "").strip()
        category_id = data.get("category_id")
        food_type = (data.get("food_type") or "Veg").strip()
        availability = (data.get("availability_status") or "Available").strip()
        image_url = (data.get("image_url") or "/static/images/food/veg-meals.jpg").strip()
        is_special = 1 if data.get("is_special") else 0
        is_popular = 1 if data.get("is_popular") else 0
        try:
            price = round(float(data.get("price", 0)), 2)
            prep_time = int(data.get("prep_time_mins", 10))
            cat_id = int(category_id)
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Invalid price, category, or preparation time."}), 400

        if not name or price <= 0:
            return jsonify({"ok": False, "error": "Item name and positive price are required."}), 400
        if food_type not in ("Veg", "Non-Veg"):
            return jsonify({"ok": False, "error": "food_type must be Veg or Non-Veg."}), 400

        ts = now_iso()
        cur = conn.execute(
            """INSERT INTO food_items (
                   category_id, name, description, price, food_type, image_url,
                   availability_status, is_special, is_popular, prep_time_mins, created_at, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                cat_id, name, description or f"Freshly prepared {name} at SmartCanteen BVC.",
                price, food_type, image_url, availability, is_special, is_popular, prep_time, ts, ts,
            ),
        )
        conn.commit()
        return jsonify({"ok": True, "id": cur.lastrowid, "message": f"Added '{name}' to menu."}), 201
    finally:
        conn.close()


@owner_bp.route("/api/owner/menu/<int:item_id>", methods=["PUT", "DELETE"])
@staff_required
def api_owner_menu_item(item_id: int):
    """Edit or delete a food item."""
    conn = get_connection()
    try:
        existing = conn.execute("SELECT * FROM food_items WHERE id = ?", (item_id,)).fetchone()
        if not existing:
            return jsonify({"ok": False, "error": "Food item not found."}), 404

        if request.method == "DELETE":
            used = conn.execute(
                "SELECT COUNT(*) FROM order_items WHERE food_item_id = ?", (item_id,)
            ).fetchone()[0]
            if used > 0:
                conn.execute(
                    "UPDATE food_items SET availability_status = 'Temporarily Unavailable', updated_at = ? WHERE id = ?",
                    (now_iso(), item_id),
                )
                conn.commit()
                return jsonify(
                    {
                        "ok": True,
                        "archived": True,
                        "message": "Item has past orders, so it was marked Temporarily Unavailable to preserve order history.",
                    }
                )
            conn.execute("DELETE FROM food_items WHERE id = ?", (item_id,))
            conn.commit()
            return jsonify({"ok": True, "message": "Food item deleted."})

        data = request.get_json(silent=True) or {}
        name = (data.get("name") or existing["name"]).strip()
        description = (data.get("description") or existing["description"]).strip()
        food_type = (data.get("food_type") or existing["food_type"]).strip()
        availability = (data.get("availability_status") or existing["availability_status"]).strip()
        image_url = (data.get("image_url") or existing["image_url"]).strip()
        category_id = int(data.get("category_id", existing["category_id"]))
        price = round(float(data.get("price", existing["price"])), 2)
        prep_time = int(data.get("prep_time_mins", existing["prep_time_mins"]))
        is_special = 1 if data.get("is_special", existing["is_special"]) else 0
        is_popular = 1 if data.get("is_popular", existing["is_popular"]) else 0

        conn.execute(
            """UPDATE food_items
               SET category_id = ?, name = ?, description = ?, price = ?, food_type = ?,
                   image_url = ?, availability_status = ?, is_special = ?, is_popular = ?,
                   prep_time_mins = ?, updated_at = ?
               WHERE id = ?""",
            (
                category_id, name, description, price, food_type, image_url,
                availability, is_special, is_popular, prep_time, now_iso(), item_id,
            ),
        )
        conn.commit()
        return jsonify({"ok": True, "message": f"Updated '{name}'."})
    finally:
        conn.close()


@owner_bp.route("/api/owner/upload-food-image", methods=["POST"])
@staff_required
def api_owner_upload_food_image():
    """Upload and optimize a real food photograph into static/images/food/."""
    file = request.files.get("image")
    if not file or not file.filename:
        return jsonify({"ok": False, "error": "Please select an image file."}), 400
    stem = re.sub(r"[^a-z0-9-]+", "-", Path(file.filename).stem.lower()).strip("-") or "dish"
    filename = f"{stem}-{secrets.token_hex(3)}.jpg"
    dest_dir = Path(__file__).resolve().parent.parent / "static" / "images" / "food"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / filename
    try:
        img = Image.open(file.stream)
        if img.mode in ("RGBA", "P", "LA"):
            bg = Image.new("RGB", img.size, (15, 23, 42))
            if img.mode == "P":
                img = img.convert("RGBA")
            bg.paste(img, mask=img.split()[-1] if img.mode in ("RGBA", "LA") else None)
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")
        img = ImageOps.fit(img, (800, 500), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
        img.save(dest_path, "JPEG", quality=88, optimize=True)
    except Exception:
        return jsonify({"ok": False, "error": "Invalid image file."}), 400
    return jsonify({"ok": True, "image_url": f"/static/images/food/{filename}"})


@owner_bp.route("/api/owner/menu/<int:item_id>/availability", methods=["PATCH"])
@staff_required
def api_owner_item_availability(item_id: int):
    """Quick-toggle a food item's availability status."""
    data = request.get_json(silent=True) or {}
    status = (data.get("availability_status") or "").strip()
    if status not in ("Available", "Sold Out", "Temporarily Unavailable"):
        return jsonify({"ok": False, "error": "Invalid availability status."}), 400

    conn = get_connection()
    try:
        cur = conn.execute(
            "UPDATE food_items SET availability_status = ?, updated_at = ? WHERE id = ?",
            (status, now_iso(), item_id),
        )
        if cur.rowcount == 0:
            return jsonify({"ok": False, "error": "Food item not found."}), 404
        conn.commit()
        return jsonify({"ok": True, "availability_status": status})
    finally:
        conn.close()


@owner_bp.route("/api/owner/slots", methods=["GET", "POST"])
@staff_required
def api_owner_slots():
    """View all pickup slots (including inactive) or create a new slot."""
    target_date = (request.args.get("date") or today_str()).strip()
    conn = get_connection()
    try:
        if request.method == "GET":
            slots = rows_to_list(
                conn.execute(
                    """SELECT s.*,
                              COALESCE((
                                  SELECT COUNT(*) FROM orders o
                                  WHERE o.slot_id = s.id AND o.pickup_date = ? AND o.order_status != 'Cancelled'
                              ), 0) AS booked_count
                       FROM pickup_slots s
                       ORDER BY s.start_time ASC""",
                    (target_date,),
                ).fetchall()
            )
            return jsonify({"ok": True, "slots": slots, "date": target_date})

        data = request.get_json(silent=True) or {}
        slot_label = (data.get("slot_label") or "").strip()
        start_time = (data.get("start_time") or "").strip()
        end_time = (data.get("end_time") or "").strip()
        max_capacity = int(data.get("max_capacity", 25))
        if not slot_label or not start_time or not end_time or max_capacity < 1:
            return jsonify({"ok": False, "error": "Valid slot label, start/end time, and capacity >= 1 required."}), 400

        cur = conn.execute(
            """INSERT INTO pickup_slots (slot_label, start_time, end_time, max_capacity, is_active, created_at)
               VALUES (?, ?, ?, ?, 1, ?)""",
            (slot_label, start_time, end_time, max_capacity, now_iso()),
        )
        conn.commit()
        return jsonify({"ok": True, "id": cur.lastrowid, "message": f"Pickup slot '{slot_label}' created."}), 201
    finally:
        conn.close()


@owner_bp.route("/api/owner/slots/<int:slot_id>", methods=["PATCH", "PUT"])
@staff_required
def api_owner_update_slot(slot_id: int):
    """Update max capacity or active status for a pickup slot."""
    data = request.get_json(silent=True) or {}
    conn = get_connection()
    try:
        slot = conn.execute("SELECT * FROM pickup_slots WHERE id = ?", (slot_id,)).fetchone()
        if not slot:
            return jsonify({"ok": False, "error": "Pickup slot not found."}), 404

        max_capacity = int(data.get("max_capacity", slot["max_capacity"]))
        if max_capacity < 1:
            return jsonify({"ok": False, "error": "Maximum capacity must be at least 1."}), 400
        is_active = 1 if data.get("is_active", slot["is_active"]) else 0
        slot_label = (data.get("slot_label") or slot["slot_label"]).strip()

        conn.execute(
            "UPDATE pickup_slots SET slot_label = ?, max_capacity = ?, is_active = ? WHERE id = ?",
            (slot_label, max_capacity, is_active, slot_id),
        )
        conn.commit()
        return jsonify({"ok": True, "message": "Pickup slot updated."})
    finally:
        conn.close()


def _fetch_orders_with_items(
    conn,
    date_filter: str | None = None,
    status_filter: str | None = None,
    search_filter: str | None = None,
) -> list[dict]:
    """Fetch orders enriched with their line items for dashboard views."""
    sql = "SELECT * FROM orders WHERE 1=1"
    params: list = []

    if date_filter:
        sql += " AND pickup_date = ?"
        params.append(date_filter)
    if status_filter and status_filter != "All":
        sql += " AND order_status = ?"
        params.append(status_filter)
    if search_filter:
        sql += " AND (UPPER(order_uid) LIKE ? OR UPPER(token_number) LIKE ? OR UPPER(roll_number) LIKE ? OR LOWER(student_name) LIKE ?)"
        like = f"%{search_filter.upper()}%"
        params.extend([like, like, like, f"%{search_filter.lower()}%"])

    sql += " ORDER BY id DESC LIMIT 200"
    orders = rows_to_list(conn.execute(sql, params).fetchall())
    if not orders:
        return []

    order_ids = [o["id"] for o in orders]
    placeholders = ",".join("?" for _ in order_ids)
    items = rows_to_list(
        conn.execute(
            f"SELECT * FROM order_items WHERE order_id IN ({placeholders}) ORDER BY id ASC",
            order_ids,
        ).fetchall()
    )
    items_by_order: dict[int, list] = {}
    for it in items:
        items_by_order.setdefault(it["order_id"], []).append(it)

    for od in orders:
        od["items"] = items_by_order.get(od["id"], [])
        try:
            od["group_members"] = json.loads(od.get("group_members") or "[]")
        except json.JSONDecodeError:
            od["group_members"] = []
    return orders
