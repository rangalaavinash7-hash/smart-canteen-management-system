"""Student-facing web pages and public/student REST API endpoints."""

import json
import secrets
from flask import Blueprint, jsonify, render_template, request

from database import get_connection, now_iso, today_str
from utils import (
    create_notification,
    generate_daily_token,
    generate_order_uid,
    generate_qr_base64,
    get_settings_dict,
    get_slots_with_availability,
    rows_to_list,
    suggest_alternative_slot,
    validate_phone,
)

student_bp = Blueprint("student", __name__)


# ---------------------------------------------------------------------------
# HTML Page Routes (No student login or registration required)
# ---------------------------------------------------------------------------

@student_bp.route("/")
def home():
    """Render the SmartCanteen homepage."""
    conn = get_connection()
    try:
        categories = rows_to_list(
            conn.execute(
                """SELECT c.*,
                          (SELECT COUNT(*) FROM food_items f WHERE f.category_id = c.id) AS item_count
                   FROM food_categories c
                   WHERE c.is_active = 1
                   ORDER BY c.display_order ASC, c.name ASC"""
            ).fetchall()
        )
        specials = rows_to_list(
            conn.execute(
                """SELECT f.*, c.name AS category_name, c.slug AS category_slug
                   FROM food_items f
                   JOIN food_categories c ON c.id = f.category_id
                   WHERE f.is_special = 1
                   ORDER BY (f.availability_status = 'Available') DESC, f.id ASC
                   LIMIT 6"""
            ).fetchall()
        )
        popular = rows_to_list(
            conn.execute(
                """SELECT f.*, c.name AS category_name, c.slug AS category_slug
                   FROM food_items f
                   JOIN food_categories c ON c.id = f.category_id
                   WHERE f.is_popular = 1
                   ORDER BY (f.availability_status = 'Available') DESC, f.id ASC
                   LIMIT 8"""
            ).fetchall()
        )
        recent_feedback = rows_to_list(
            conn.execute(
                """SELECT student_name, roll_number, rating, comment, created_at
                   FROM feedback
                   ORDER BY id DESC
                   LIMIT 4"""
            ).fetchall()
        )
        settings = get_settings_dict(conn)
        slots = get_slots_with_availability(conn, today_str())
        total_items = conn.execute("SELECT COUNT(*) FROM food_items").fetchone()[0]
        total_orders = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        return render_template(
            "index.html",
            categories=categories,
            specials=specials,
            popular=popular,
            recent_feedback=recent_feedback,
            settings=settings,
            slots=slots,
            total_items=total_items,
            total_orders=total_orders,
        )
    finally:
        conn.close()


@student_bp.route("/menu")
def menu_page():
    """Render the full searchable & filterable food menu page."""
    conn = get_connection()
    try:
        categories = rows_to_list(
            conn.execute(
                """SELECT * FROM food_categories
                   WHERE is_active = 1
                   ORDER BY display_order ASC, name ASC"""
            ).fetchall()
        )
        settings = get_settings_dict(conn)
        return render_template("menu.html", categories=categories, settings=settings)
    finally:
        conn.close()


@student_bp.route("/cart")
def cart_page():
    """Render the shopping cart page."""
    settings = get_settings_dict()
    return render_template("cart.html", settings=settings)


@student_bp.route("/checkout")
def checkout_page():
    """Render the login-free checkout & scheduled pickup page."""
    settings = get_settings_dict()
    return render_template(
        "checkout.html",
        settings=settings,
        default_date=today_str(),
    )


@student_bp.route("/order-tracking")
@student_bp.route("/order-tracking/<order_uid>")
@student_bp.route("/track")
def order_tracking_page(order_uid: str = ""):
    """Render the real-time order tracking & QR pickup pass page."""
    settings = get_settings_dict()
    initial_uid = order_uid or request.args.get("order_id", "")
    return render_template(
        "order_tracking.html",
        settings=settings,
        initial_order_uid=initial_uid,
    )


# ---------------------------------------------------------------------------
# Public / Student REST API Endpoints
# ---------------------------------------------------------------------------

@student_bp.route("/api/categories", methods=["GET"])
def api_get_categories():
    """Return all active food categories."""
    conn = get_connection()
    try:
        rows = rows_to_list(
            conn.execute(
                """SELECT c.*,
                          (SELECT COUNT(*) FROM food_items f WHERE f.category_id = c.id) AS item_count
                   FROM food_categories c
                   WHERE c.is_active = 1
                   ORDER BY c.display_order ASC, c.name ASC"""
            ).fetchall()
        )
        return jsonify({"ok": True, "categories": rows})
    finally:
        conn.close()


@student_bp.route("/api/menu", methods=["GET"])
def api_get_menu():
    """Query food items with search, category, veg/non-veg, availability, and sorting."""
    category = (request.args.get("category") or "").strip()
    search = (request.args.get("search") or "").strip().lower()
    food_type = (request.args.get("food_type") or "").strip()
    availability = (request.args.get("availability") or "").strip()
    only_special = request.args.get("special") == "1"
    only_popular = request.args.get("popular") == "1"
    sort_by = (request.args.get("sort") or "popular").strip()

    sql = """
        SELECT f.*, c.name AS category_name, c.slug AS category_slug, c.icon AS category_icon
        FROM food_items f
        JOIN food_categories c ON c.id = f.category_id
        WHERE c.is_active = 1
    """
    params: list = []

    if category and category.lower() != "all":
        if category.isdigit():
            sql += " AND c.id = ?"
            params.append(int(category))
        else:
            sql += " AND (LOWER(c.slug) = ? OR LOWER(c.name) = ?)"
            params.extend([category.lower(), category.lower()])

    if search:
        sql += " AND (LOWER(f.name) LIKE ? OR LOWER(f.description) LIKE ? OR LOWER(c.name) LIKE ?)"
        like = f"%{search}%"
        params.extend([like, like, like])

    if food_type in ("Veg", "Non-Veg"):
        sql += " AND f.food_type = ?"
        params.append(food_type)

    if availability in ("Available", "Sold Out", "Temporarily Unavailable"):
        sql += " AND f.availability_status = ?"
        params.append(availability)

    if only_special:
        sql += " AND f.is_special = 1"
    if only_popular:
        sql += " AND f.is_popular = 1"

    order_map = {
        "popular": "(f.availability_status = 'Available') DESC, f.is_popular DESC, f.is_special DESC, c.display_order ASC, f.id ASC",
        "price_asc": "(f.availability_status = 'Available') DESC, f.price ASC, f.name ASC",
        "price_desc": "(f.availability_status = 'Available') DESC, f.price DESC, f.name ASC",
        "name_asc": "f.name ASC",
        "prep_asc": "(f.availability_status = 'Available') DESC, f.prep_time_mins ASC",
    }
    sql += f" ORDER BY {order_map.get(sort_by, order_map['popular'])}"

    conn = get_connection()
    try:
        items = rows_to_list(conn.execute(sql, params).fetchall())
        return jsonify({"ok": True, "items": items, "count": len(items)})
    finally:
        conn.close()


@student_bp.route("/api/slots", methods=["GET"])
def api_get_slots():
    """Return pickup time slots with live booking counts for a given date."""
    pickup_date = (request.args.get("date") or today_str()).strip()
    conn = get_connection()
    try:
        slots = get_slots_with_availability(conn, pickup_date)
        recommended = next((s for s in slots if not s["is_full"]), None)
        return jsonify(
            {
                "ok": True,
                "pickup_date": pickup_date,
                "slots": slots,
                "recommended_slot": recommended,
            }
        )
    finally:
        conn.close()


@student_bp.route("/api/orders", methods=["POST"])
def api_create_order():
    """Validate and place a new student or classroom group food pre-order without login."""
    data = request.get_json(silent=True) or {}

    student_name = (data.get("student_name") or "").strip()
    roll_number = (data.get("roll_number") or "").strip().upper()
    department = (data.get("department") or "").strip()
    class_section = (data.get("class_section") or "").strip()
    contact_number = (data.get("contact_number") or "").strip()
    pickup_date = (data.get("pickup_date") or today_str()).strip()
    slot_id = data.get("slot_id")
    payment_method = (data.get("payment_method") or "").strip()
    special_instructions = (data.get("special_instructions") or "").strip()[:300]

    is_group_order = 1 if data.get("is_group_order") else 0
    group_name = (data.get("group_name") or "").strip()[:80]
    raw_members = data.get("group_members") or []
    if not isinstance(raw_members, list):
        raw_members = []
    group_members = [str(m).strip()[:60] for m in raw_members if str(m).strip()]

    items_req = data.get("items") or []

    # Field validation
    errors = []
    if len(student_name) < 2:
        errors.append("Student Name is required (at least 2 characters).")
    if len(roll_number) < 4:
        errors.append("Valid Roll Number is required (e.g. 23221A0501).")
    if not department:
        errors.append("Department is required.")
    if not class_section:
        errors.append("Class / Section is required.")
    if not validate_phone(contact_number):
        errors.append("Valid 10-digit Indian Contact Number is required.")
    if not pickup_date:
        errors.append("Pickup Date is required.")
    if not slot_id:
        errors.append("Preferred Pickup Time slot is required.")
    if payment_method not in ("UPI", "Cash"):
        errors.append("Payment Method must be either 'UPI' or 'Cash'.")
    if not isinstance(items_req, list) or len(items_req) == 0:
        errors.append("Your cart is empty. Add at least one food item.")

    if errors:
        return jsonify({"ok": False, "error": errors[0], "errors": errors}), 400

    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")

        # Validate slot & check live capacity inside transaction
        slot = conn.execute(
            "SELECT * FROM pickup_slots WHERE id = ? AND is_active = 1",
            (int(slot_id),),
        ).fetchone()
        if not slot:
            conn.rollback()
            return jsonify({"ok": False, "error": "Selected pickup slot is invalid or inactive."}), 400

        booked = conn.execute(
            """SELECT COUNT(*) FROM orders
               WHERE slot_id = ? AND pickup_date = ? AND order_status != 'Cancelled'""",
            (slot["id"], pickup_date),
        ).fetchone()[0]

        if booked >= slot["max_capacity"]:
            all_slots = get_slots_with_availability(conn, pickup_date)
            suggested = suggest_alternative_slot(all_slots, slot["id"])
            conn.rollback()
            msg = f"Pickup slot '{slot['slot_label']}' has reached its maximum capacity ({slot['max_capacity']} orders)."
            if suggested:
                msg += f" Suggested available slot: {suggested['slot_label']}."
            return jsonify(
                {
                    "ok": False,
                    "code": "SLOT_FULL",
                    "error": msg,
                    "suggested_slot": suggested,
                    "slots": all_slots,
                }
            ), 409

        # Validate every food item against DB (never trust client-sent prices)
        validated_items = []
        subtotal = 0.0
        for entry in items_req:
            fid = entry.get("food_item_id")
            qty = entry.get("quantity", 0)
            member_label = str(entry.get("member_label") or "").strip()[:50]
            try:
                fid_int = int(fid)
                qty_int = int(qty)
            except (TypeError, ValueError):
                conn.rollback()
                return jsonify({"ok": False, "error": "Invalid food item or quantity."}), 400

            if qty_int < 1 or qty_int > 30:
                conn.rollback()
                return jsonify({"ok": False, "error": "Item quantity must be between 1 and 30."}), 400

            db_item = conn.execute(
                "SELECT * FROM food_items WHERE id = ?", (fid_int,)
            ).fetchone()
            if not db_item:
                conn.rollback()
                return jsonify({"ok": False, "error": f"Food item #{fid_int} not found."}), 404
            if db_item["availability_status"] != "Available":
                conn.rollback()
                return jsonify(
                    {
                        "ok": False,
                        "error": f"'{db_item['name']}' is currently {db_item['availability_status']}. Please remove it from your cart.",
                    }
                ), 400

            line_total = round(float(db_item["price"]) * qty_int, 2)
            subtotal = round(subtotal + line_total, 2)
            validated_items.append(
                {
                    "food_item_id": db_item["id"],
                    "item_name": db_item["name"],
                    "food_type": db_item["food_type"],
                    "unit_price": float(db_item["price"]),
                    "quantity": qty_int,
                    "line_total": line_total,
                    "member_label": member_label,
                }
            )

        settings = get_settings_dict(conn)
        tax_pct = float(settings.get("tax_percent", "0") or 0)
        tax_amount = round(subtotal * (tax_pct / 100.0), 2)
        total_amount = round(subtotal + tax_amount, 2)

        order_uid = generate_order_uid()
        token_number = generate_daily_token(conn, pickup_date)
        qr_token = f"QR-{order_uid}-{secrets.token_hex(4).upper()}"
        ts = now_iso()

        initial_payment_status = "Cash on Pickup" if payment_method == "Cash" else "Pending"

        cur = conn.execute(
            """INSERT INTO orders (
                   order_uid, token_number, student_name, roll_number, department, class_section,
                   contact_number, pickup_date, slot_id, pickup_slot_label, is_group_order,
                   group_name, group_members, special_instructions, subtotal, tax_amount, total_amount,
                   payment_method, payment_status, order_status, qr_token, qr_verified, created_at, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Order Placed', ?, 0, ?, ?)""",
            (
                order_uid,
                token_number,
                student_name,
                roll_number,
                department,
                class_section,
                contact_number,
                pickup_date,
                slot["id"],
                slot["slot_label"],
                is_group_order,
                group_name,
                json.dumps(group_members),
                special_instructions,
                subtotal,
                tax_amount,
                total_amount,
                payment_method,
                initial_payment_status,
                qr_token,
                ts,
                ts,
            ),
        )
        order_id = cur.lastrowid

        for vi in validated_items:
            conn.execute(
                """INSERT INTO order_items (
                       order_id, food_item_id, item_name, food_type, unit_price, quantity, line_total, member_label
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    order_id,
                    vi["food_item_id"],
                    vi["item_name"],
                    vi["food_type"],
                    vi["unit_price"],
                    vi["quantity"],
                    vi["line_total"],
                    vi["member_label"],
                ),
            )

        upi_session = None
        if payment_method == "Cash":
            conn.execute(
                """INSERT INTO payments (
                       order_id, order_uid, payment_method, amount, gateway_mode, gateway_order_id,
                       status, created_at
                   ) VALUES (?, ?, 'Cash', ?, 'CASH_COUNTER', ?, 'Pending Cash', ?)""",
                (order_id, order_uid, total_amount, f"CASH-{order_uid}", ts),
            )
            create_notification(
                conn,
                order_id,
                order_uid,
                "student",
                "Order Successfully Placed!",
                f"Order {order_uid} (Token {token_number}) placed for {slot['slot_label']}. Pay ₹{total_amount:.2f} cash at counter.",
                "Order Placed",
            )
        else:
            gateway_order_id = f"PAY-TEST-{secrets.token_hex(4).upper()}"
            challenge_token = secrets.token_urlsafe(18)
            conn.execute(
                """INSERT INTO payments (
                       order_id, order_uid, payment_method, amount, gateway_mode, gateway_order_id,
                       verification_challenge, status, created_at
                   ) VALUES (?, ?, 'UPI', ?, 'TEST_UPI_GATEWAY', ?, ?, 'Initiated', ?)""",
                (order_id, order_uid, total_amount, gateway_order_id, challenge_token, ts),
            )
            merchant_vpa = settings.get("merchant_upi_vpa", "smartcanteen.bvc@oksbi")
            merchant_name = settings.get("merchant_name", "BVC SmartCanteen")
            upi_uri = (
                f"upi://pay?pa={merchant_vpa}&pn={merchant_name.replace(' ', '%20')}"
                f"&am={total_amount:.2f}&cu=INR&tr={gateway_order_id}&tn=Order%20{order_uid}"
            )
            upi_session = {
                "gateway_order_id": gateway_order_id,
                "test_auth_token": challenge_token,
                "amount": total_amount,
                "merchant_vpa": merchant_vpa,
                "upi_uri": upi_uri,
                "upi_qr_base64": generate_qr_base64(upi_uri),
                "gateway_mode": "TEST_MODE",
            }
            create_notification(
                conn,
                order_id,
                order_uid,
                "student",
                "Order Created – Complete UPI Payment",
                f"Order {order_uid} created. Complete test-mode UPI verification of ₹{total_amount:.2f} to confirm payment.",
                "Order Placed",
            )

        create_notification(
            conn,
            order_id,
            order_uid,
            "owner",
            f"New Order {token_number}",
            f"{student_name} ({department} {class_section}) placed {len(validated_items)} item(s) for {slot['slot_label']}.",
            "New Order",
        )

        conn.commit()
        return jsonify(
            {
                "ok": True,
                "order_uid": order_uid,
                "token_number": token_number,
                "total_amount": total_amount,
                "payment_method": payment_method,
                "payment_status": initial_payment_status,
                "order_status": "Order Placed",
                "pickup_slot_label": slot["slot_label"],
                "pickup_date": pickup_date,
                "upi_session": upi_session,
            }
        ), 201
    except Exception as exc:
        conn.rollback()
        return jsonify({"ok": False, "error": f"Failed to place order: {exc}"}), 500
    finally:
        conn.close()


@student_bp.route("/api/orders/lookup", methods=["GET"])
def api_lookup_orders():
    """Search orders by Order ID, Token Number, or Roll Number."""
    query = (request.args.get("query") or "").strip().upper()
    if not query:
        return jsonify({"ok": False, "error": "Please enter an Order ID, Token, or Roll Number."}), 400

    conn = get_connection()
    try:
        rows = rows_to_list(
            conn.execute(
                """SELECT order_uid, token_number, student_name, roll_number, department,
                          pickup_date, pickup_slot_label, total_amount, payment_method,
                          payment_status, order_status, is_group_order, created_at
                   FROM orders
                   WHERE UPPER(order_uid) = ? OR UPPER(token_number) = ? OR UPPER(roll_number) = ?
                   ORDER BY id DESC
                   LIMIT 15""",
                (query, query, query),
            ).fetchall()
        )
        return jsonify({"ok": True, "orders": rows})
    finally:
        conn.close()


@student_bp.route("/api/orders/<order_uid>", methods=["GET"])
def api_get_order_detail(order_uid: str):
    """Fetch complete live tracking details, items, payment, feedback, and QR code."""
    conn = get_connection()
    try:
        order = conn.execute(
            "SELECT * FROM orders WHERE UPPER(order_uid) = ?",
            (order_uid.strip().upper(),),
        ).fetchone()
        if not order:
            return jsonify({"ok": False, "error": "Order not found."}), 404

        order_dict = dict(order)
        try:
            order_dict["group_members"] = json.loads(order_dict.get("group_members") or "[]")
        except json.JSONDecodeError:
            order_dict["group_members"] = []

        items = rows_to_list(
            conn.execute(
                "SELECT * FROM order_items WHERE order_id = ? ORDER BY id ASC",
                (order["id"],),
            ).fetchall()
        )
        payment = conn.execute(
            """SELECT id, order_id, order_uid, payment_method, amount, gateway_mode,
                      gateway_order_id, transaction_ref, payer_vpa_masked, status,
                      verified_by, verified_at, created_at
               FROM payments
               WHERE order_id = ?
               ORDER BY id DESC LIMIT 1""",
            (order["id"],),
        ).fetchone()
        feedback = conn.execute(
            "SELECT * FROM feedback WHERE order_id = ?",
            (order["id"],),
        ).fetchone()
        notifications = rows_to_list(
            conn.execute(
                """SELECT * FROM notifications
                   WHERE order_id = ? AND recipient_type = 'student'
                   ORDER BY id DESC LIMIT 20""",
                (order["id"],),
            ).fetchall()
        )

        qr_payload = f"SMARTCANTEEN|ORDER:{order['order_uid']}|TOKEN:{order['qr_token']}"
        qr_image = generate_qr_base64(qr_payload)

        can_cancel = order["order_status"] in ("Order Placed", "Order Accepted")
        can_feedback = order["order_status"] == "Collected" and feedback is None

        return jsonify(
            {
                "ok": True,
                "order": order_dict,
                "items": items,
                "payment": dict(payment) if payment else None,
                "feedback": dict(feedback) if feedback else None,
                "notifications": notifications,
                "qr_image": qr_image,
                "qr_payload": qr_payload,
                "can_cancel": can_cancel,
                "can_feedback": can_feedback,
            }
        )
    finally:
        conn.close()


@student_bp.route("/api/orders/<order_uid>/cancel", methods=["POST"])
def api_cancel_order(order_uid: str):
    """Cancel an order ONLY if food preparation has not started yet."""
    data = request.get_json(silent=True) or {}
    reason = (data.get("reason") or "Cancelled by student before preparation").strip()[:200]

    conn = get_connection()
    try:
        order = conn.execute(
            "SELECT * FROM orders WHERE UPPER(order_uid) = ?",
            (order_uid.strip().upper(),),
        ).fetchone()
        if not order:
            return jsonify({"ok": False, "error": "Order not found."}), 404

        if order["order_status"] not in ("Order Placed", "Order Accepted"):
            return jsonify(
                {
                    "ok": False,
                    "error": (
                        f"Cannot cancel order because its current status is '{order['order_status']}'. "
                        "Per canteen rules, cancellation is only allowed before food preparation begins."
                    ),
                }
            ), 400

        new_pay_status = "Refunded" if order["payment_status"] == "Paid" else order["payment_status"]
        ts = now_iso()
        conn.execute(
            """UPDATE orders
               SET order_status = 'Cancelled', payment_status = ?, cancel_reason = ?, updated_at = ?
               WHERE id = ?""",
            (new_pay_status, reason, ts, order["id"]),
        )
        create_notification(
            conn,
            order["id"],
            order["order_uid"],
            "student",
            "Order Cancelled",
            f"Order {order['order_uid']} has been cancelled ({reason}).",
            "Order Cancelled",
        )
        create_notification(
            conn,
            order["id"],
            order["order_uid"],
            "owner",
            f"Order {order['token_number']} Cancelled",
            f"Student cancelled order {order['order_uid']}: {reason}",
            "Order Cancelled",
        )
        conn.commit()
        return jsonify(
            {
                "ok": True,
                "order_status": "Cancelled",
                "payment_status": new_pay_status,
                "message": "Order cancelled successfully.",
            }
        )
    finally:
        conn.close()


@student_bp.route("/api/orders/<order_uid>/feedback", methods=["POST"])
def api_submit_feedback(order_uid: str):
    """Submit student feedback & rating after collecting an order."""
    data = request.get_json(silent=True) or {}
    try:
        rating = int(data.get("rating", 0))
        food_rating = int(data.get("food_rating", rating))
        speed_rating = int(data.get("speed_rating", rating))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Ratings must be integers from 1 to 5."}), 400

    comment = (data.get("comment") or "").strip()[:500]
    if not (1 <= rating <= 5 and 1 <= food_rating <= 5 and 1 <= speed_rating <= 5):
        return jsonify({"ok": False, "error": "Ratings must be between 1 and 5 stars."}), 400

    conn = get_connection()
    try:
        order = conn.execute(
            "SELECT * FROM orders WHERE UPPER(order_uid) = ?",
            (order_uid.strip().upper(),),
        ).fetchone()
        if not order:
            return jsonify({"ok": False, "error": "Order not found."}), 404
        if order["order_status"] != "Collected":
            return jsonify(
                {
                    "ok": False,
                    "error": "Feedback can only be submitted after your order is Collected.",
                }
            ), 400

        existing = conn.execute(
            "SELECT id FROM feedback WHERE order_id = ?", (order["id"],)
        ).fetchone()
        if existing:
            return jsonify({"ok": False, "error": "Feedback already submitted for this order."}), 409

        conn.execute(
            """INSERT INTO feedback (
                   order_id, order_uid, student_name, roll_number, rating, food_rating, speed_rating, comment, created_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                order["id"],
                order["order_uid"],
                order["student_name"],
                order["roll_number"],
                rating,
                food_rating,
                speed_rating,
                comment,
                now_iso(),
            ),
        )
        conn.commit()
        return jsonify({"ok": True, "message": "Thank you! Your feedback has been recorded."}), 201
    finally:
        conn.close()


@student_bp.route("/api/notifications", methods=["GET"])
def api_get_student_notifications():
    """Fetch recent student notifications for one or more order_uids."""
    order_uids_raw = (request.args.get("order_uids") or "").strip()
    if not order_uids_raw:
        return jsonify({"ok": True, "notifications": []})

    uids = [u.strip().upper() for u in order_uids_raw.split(",") if u.strip()][:10]
    if not uids:
        return jsonify({"ok": True, "notifications": []})

    placeholders = ",".join("?" for _ in uids)
    conn = get_connection()
    try:
        rows = rows_to_list(
            conn.execute(
                f"""SELECT * FROM notifications
                    WHERE recipient_type = 'student' AND UPPER(order_uid) IN ({placeholders})
                    ORDER BY id DESC LIMIT 30""",
                uids,
            ).fetchall()
        )
        return jsonify({"ok": True, "notifications": rows})
    finally:
        conn.close()


@student_bp.route("/api/notifications/mark-read", methods=["POST"])
def api_mark_notifications_read():
    """Mark notifications as read by IDs."""
    data = request.get_json(silent=True) or {}
    ids = data.get("ids") or []
    if not ids:
        return jsonify({"ok": True})
    clean_ids = [int(i) for i in ids if str(i).isdigit()]
    if not clean_ids:
        return jsonify({"ok": True})

    placeholders = ",".join("?" for _ in clean_ids)
    conn = get_connection()
    try:
        conn.execute(f"UPDATE notifications SET is_read = 1 WHERE id IN ({placeholders})", clean_ids)
        conn.commit()
        return jsonify({"ok": True})
    finally:
        conn.close()
