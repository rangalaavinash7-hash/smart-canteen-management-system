"""Admin Dashboard pages, analytics, reports, category/staff management, and settings."""

import csv
import io
import json
from datetime import datetime, timedelta
from flask import Blueprint, Response, jsonify, render_template, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from database import get_connection, now_iso, today_str
from utils import admin_required, get_settings_dict, rows_to_list

admin_bp = Blueprint("admin", __name__)


@admin_bp.route("/admin")
@admin_bp.route("/admin/login")
def admin_dashboard_page():
    """Render the Admin Dashboard page."""
    settings = get_settings_dict()
    return render_template(
        "admin_dashboard.html",
        settings=settings,
        admin_user=session.get("admin_user"),
    )


@admin_bp.route("/api/admin/login", methods=["POST"])
def api_admin_login():
    """Authenticate an administrator account."""
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    if not username or not password:
        return jsonify({"ok": False, "error": "Username and password are required."}), 400

    conn = get_connection()
    try:
        admin = conn.execute(
            "SELECT * FROM admin_accounts WHERE username = ? AND is_active = 1",
            (username,),
        ).fetchone()
        if not admin or not check_password_hash(admin["password_hash"], password):
            return jsonify({"ok": False, "error": "Invalid administrator credentials."}), 401

        conn.execute(
            "UPDATE admin_accounts SET last_login = ? WHERE id = ?",
            (now_iso(), admin["id"]),
        )
        conn.commit()
        user_info = {
            "id": admin["id"],
            "username": admin["username"],
            "full_name": admin["full_name"],
            "email": admin["email"],
            "role": "admin",
        }
        session["admin_user"] = user_info
        return jsonify({"ok": True, "user": user_info})
    finally:
        conn.close()


@admin_bp.route("/api/admin/logout", methods=["POST"])
def api_admin_logout():
    """Sign out of the admin session."""
    session.pop("admin_user", None)
    return jsonify({"ok": True})


@admin_bp.route("/api/admin/session", methods=["GET"])
def api_admin_session():
    """Check current admin login state."""
    user = session.get("admin_user")
    return jsonify({"ok": True, "authenticated": bool(user), "user": user})


@admin_bp.route("/api/admin/analytics", methods=["GET"])
@admin_required
def api_admin_analytics():
    """Compute live KPIs, Chart.js series, and food demand insights from SQLite."""
    today = today_str()
    conn = get_connection()
    try:
        total_orders = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        todays_orders = conn.execute(
            "SELECT COUNT(*) FROM orders WHERE pickup_date = ?", (today,)
        ).fetchone()[0]
        total_revenue = conn.execute(
            """SELECT COALESCE(SUM(total_amount), 0)
               FROM orders
               WHERE order_status != 'Cancelled' AND payment_status != 'Failed'"""
        ).fetchone()[0]
        todays_revenue = conn.execute(
            """SELECT COALESCE(SUM(total_amount), 0)
               FROM orders
               WHERE pickup_date = ? AND order_status != 'Cancelled' AND payment_status != 'Failed'""",
            (today,),
        ).fetchone()[0]
        pending_orders = conn.execute(
            """SELECT COUNT(*) FROM orders
               WHERE order_status IN ('Order Placed', 'Order Accepted', 'Preparing', 'Ready for Pickup')"""
        ).fetchone()[0]
        completed_orders = conn.execute(
            "SELECT COUNT(*) FROM orders WHERE order_status = 'Collected'"
        ).fetchone()[0]
        cancelled_orders = conn.execute(
            "SELECT COUNT(*) FROM orders WHERE order_status = 'Cancelled'"
        ).fetchone()[0]
        avg_rating_row = conn.execute(
            "SELECT COALESCE(AVG(rating), 0) AS avg_r, COUNT(*) AS cnt FROM feedback"
        ).fetchone()

        # Daily Sales (last 7 days)
        daily_rows = conn.execute(
            """SELECT pickup_date AS day,
                      COUNT(*) AS order_count,
                      COALESCE(SUM(CASE WHEN order_status != 'Cancelled' AND payment_status != 'Failed' THEN total_amount ELSE 0 END), 0) AS revenue
               FROM orders
               GROUP BY pickup_date
               ORDER BY pickup_date DESC
               LIMIT 14"""
        ).fetchall()
        daily_map = {r["day"]: dict(r) for r in daily_rows}
        daily_series = []
        base_dt = datetime.now()
        for offset in range(6, -1, -1):
            d_str = (base_dt - timedelta(days=offset)).strftime("%Y-%m-%d")
            entry = daily_map.get(d_str, {"day": d_str, "order_count": 0, "revenue": 0.0})
            daily_series.append(
                {
                    "day": d_str,
                    "label": (base_dt - timedelta(days=offset)).strftime("%d %b"),
                    "order_count": entry["order_count"],
                    "revenue": round(float(entry["revenue"]), 2),
                }
            )

        # Weekly Report (grouped by strftime %Y-W%W)
        weekly_series = rows_to_list(
            conn.execute(
                """SELECT strftime('%Y-W%W', pickup_date) AS week_label,
                          COUNT(*) AS order_count,
                          COALESCE(SUM(CASE WHEN order_status != 'Cancelled' AND payment_status != 'Failed' THEN total_amount ELSE 0 END), 0) AS revenue
                   FROM orders
                   GROUP BY week_label
                   ORDER BY week_label DESC
                   LIMIT 8"""
            ).fetchall()
        )
        weekly_series.reverse()

        # Monthly Report
        monthly_series = rows_to_list(
            conn.execute(
                """SELECT strftime('%Y-%m', pickup_date) AS month_label,
                          COUNT(*) AS order_count,
                          COALESCE(SUM(CASE WHEN order_status != 'Cancelled' AND payment_status != 'Failed' THEN total_amount ELSE 0 END), 0) AS revenue
                   FROM orders
                   GROUP BY month_label
                   ORDER BY month_label DESC
                   LIMIT 6"""
            ).fetchall()
        )
        monthly_series.reverse()

        # Category Breakdown
        category_breakdown = rows_to_list(
            conn.execute(
                """SELECT c.name AS category_name,
                          COALESCE(SUM(oi.quantity), 0) AS qty_sold,
                          COALESCE(SUM(oi.line_total), 0) AS revenue
                   FROM order_items oi
                   JOIN food_items f ON f.id = oi.food_item_id
                   JOIN food_categories c ON c.id = f.category_id
                   JOIN orders o ON o.id = oi.order_id
                   WHERE o.order_status != 'Cancelled'
                   GROUP BY c.id
                   ORDER BY revenue DESC"""
            ).fetchall()
        )

        # Slot-wise / Time-of-day Food Demand Analytics
        slot_demand = rows_to_list(
            conn.execute(
                """SELECT o.pickup_slot_label,
                          COUNT(DISTINCT o.id) AS total_orders,
                          COALESCE(SUM(o.total_amount), 0) AS revenue,
                          (
                              SELECT oi2.item_name
                              FROM order_items oi2
                              JOIN orders o2 ON o2.id = oi2.order_id
                              WHERE o2.pickup_slot_label = o.pickup_slot_label
                                AND o2.order_status != 'Cancelled'
                              GROUP BY oi2.item_name
                              ORDER BY SUM(oi2.quantity) DESC
                              LIMIT 1
                          ) AS top_item
                   FROM orders o
                   WHERE o.order_status != 'Cancelled'
                   GROUP BY o.pickup_slot_label
                   ORDER BY o.pickup_slot_label ASC"""
            ).fetchall()
        )

        # Top Selling Items
        top_items = rows_to_list(
            conn.execute(
                """SELECT oi.item_name,
                          SUM(oi.quantity) AS total_qty,
                          SUM(oi.line_total) AS total_revenue
                   FROM order_items oi
                   JOIN orders o ON o.id = oi.order_id
                   WHERE o.order_status != 'Cancelled'
                   GROUP BY oi.item_name
                   ORDER BY total_qty DESC
                   LIMIT 8"""
            ).fetchall()
        )

        # Payment Split
        payment_split = rows_to_list(
            conn.execute(
                """SELECT payment_method,
                          COUNT(*) AS order_count,
                          COALESCE(SUM(total_amount), 0) AS amount
                   FROM orders
                   WHERE order_status != 'Cancelled'
                   GROUP BY payment_method"""
            ).fetchall()
        )

        return jsonify(
            {
                "ok": True,
                "kpis": {
                    "total_orders": total_orders,
                    "todays_orders": todays_orders,
                    "total_revenue": round(float(total_revenue), 2),
                    "todays_revenue": round(float(todays_revenue), 2),
                    "pending_orders": pending_orders,
                    "completed_orders": completed_orders,
                    "cancelled_orders": cancelled_orders,
                    "avg_rating": round(float(avg_rating_row["avg_r"]), 2),
                    "feedback_count": avg_rating_row["cnt"],
                },
                "daily_series": daily_series,
                "weekly_series": weekly_series,
                "monthly_series": monthly_series,
                "category_breakdown": category_breakdown,
                "slot_demand": slot_demand,
                "top_items": top_items,
                "payment_split": payment_split,
            }
        )
    finally:
        conn.close()


@admin_bp.route("/api/admin/orders", methods=["GET"])
@admin_required
def api_admin_orders():
    """Return detailed student orders for admin inspection."""
    status = (request.args.get("status") or "").strip()
    search = (request.args.get("search") or "").strip()
    date_filter = (request.args.get("date") or "").strip()

    sql = "SELECT * FROM orders WHERE 1=1"
    params: list = []
    if status and status != "All":
        sql += " AND order_status = ?"
        params.append(status)
    if date_filter:
        sql += " AND pickup_date = ?"
        params.append(date_filter)
    if search:
        sql += " AND (UPPER(order_uid) LIKE ? OR UPPER(roll_number) LIKE ? OR LOWER(student_name) LIKE ? OR UPPER(department) LIKE ?)"
        s_up = f"%{search.upper()}%"
        params.extend([s_up, s_up, f"%{search.lower()}%", s_up])
    sql += " ORDER BY id DESC LIMIT 300"

    conn = get_connection()
    try:
        orders = rows_to_list(conn.execute(sql, params).fetchall())
        if orders:
            ids = [o["id"] for o in orders]
            ph = ",".join("?" for _ in ids)
            items = rows_to_list(
                conn.execute(f"SELECT * FROM order_items WHERE order_id IN ({ph})", ids).fetchall()
            )
            by_order: dict[int, list] = {}
            for it in items:
                by_order.setdefault(it["order_id"], []).append(it)
            for od in orders:
                od["items"] = by_order.get(od["id"], [])
                try:
                    od["group_members"] = json.loads(od.get("group_members") or "[]")
                except json.JSONDecodeError:
                    od["group_members"] = []
        return jsonify({"ok": True, "orders": orders})
    finally:
        conn.close()


@admin_bp.route("/api/admin/payments", methods=["GET"])
@admin_required
def api_admin_payments():
    """Return payment transaction logs and totals."""
    conn = get_connection()
    try:
        rows = rows_to_list(
            conn.execute(
                """SELECT p.id, p.order_id, p.order_uid, p.payment_method, p.amount,
                          p.gateway_mode, p.gateway_order_id, p.transaction_ref,
                          p.payer_vpa_masked, p.status, p.verified_by, p.verified_at,
                          p.created_at, o.student_name, o.roll_number, o.order_status
                   FROM payments p
                   JOIN orders o ON o.id = p.order_id
                   ORDER BY p.id DESC
                   LIMIT 200"""
            ).fetchall()
        )
        return jsonify({"ok": True, "payments": rows})
    finally:
        conn.close()


@admin_bp.route("/api/admin/reports", methods=["GET"])
@admin_required
def api_admin_reports():
    """Return daily, weekly, or monthly aggregated sales reports."""
    period = (request.args.get("period") or "daily").strip().lower()
    conn = get_connection()
    try:
        if period == "weekly":
            group_expr = "strftime('%Y-W%W', pickup_date)"
        elif period == "monthly":
            group_expr = "strftime('%Y-%m', pickup_date)"
        else:
            period = "daily"
            group_expr = "pickup_date"

        rows = rows_to_list(
            conn.execute(
                f"""SELECT {group_expr} AS period_label,
                           COUNT(*) AS total_orders,
                           SUM(CASE WHEN order_status = 'Collected' THEN 1 ELSE 0 END) AS collected_orders,
                           SUM(CASE WHEN order_status = 'Cancelled' THEN 1 ELSE 0 END) AS cancelled_orders,
                           COALESCE(SUM(CASE WHEN payment_method = 'UPI' AND order_status != 'Cancelled' THEN total_amount ELSE 0 END), 0) AS upi_sales,
                           COALESCE(SUM(CASE WHEN payment_method = 'Cash' AND order_status != 'Cancelled' THEN total_amount ELSE 0 END), 0) AS cash_sales,
                           COALESCE(SUM(CASE WHEN order_status != 'Cancelled' AND payment_status != 'Failed' THEN total_amount ELSE 0 END), 0) AS total_revenue
                    FROM orders
                    GROUP BY period_label
                    ORDER BY period_label DESC
                    LIMIT 30"""
            ).fetchall()
        )
        return jsonify({"ok": True, "period": period, "rows": rows})
    finally:
        conn.close()


@admin_bp.route("/api/admin/reports/export", methods=["GET"])
@admin_required
def api_admin_export_csv():
    """Download all orders as CSV for Excel/auditing."""
    conn = get_connection()
    try:
        rows = conn.execute(
            """SELECT order_uid, token_number, student_name, roll_number, department,
                      class_section, contact_number, pickup_date, pickup_slot_label,
                      total_amount, payment_method, payment_status, order_status, created_at
               FROM orders
               ORDER BY id DESC"""
        ).fetchall()
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "Order ID", "Token", "Student Name", "Roll Number", "Department",
                "Section", "Phone", "Pickup Date", "Pickup Slot",
                "Total (INR)", "Payment Method", "Payment Status", "Order Status", "Created At",
            ]
        )
        for r in rows:
            writer.writerow([r[col] for col in r.keys()])

        return Response(
            output.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=smartcanteen_orders_report.csv"},
        )
    finally:
        conn.close()


@admin_bp.route("/api/admin/categories", methods=["GET", "POST"])
@admin_required
def api_admin_categories():
    """List or create food categories."""
    conn = get_connection()
    try:
        if request.method == "GET":
            rows = rows_to_list(
                conn.execute(
                    """SELECT c.*,
                              (SELECT COUNT(*) FROM food_items f WHERE f.category_id = c.id) AS item_count
                       FROM food_categories c
                       ORDER BY c.display_order ASC, c.id ASC"""
                ).fetchall()
            )
            return jsonify({"ok": True, "categories": rows})

        data = request.get_json(silent=True) or {}
        name = (data.get("name") or "").strip()
        icon = (data.get("icon") or "🍽️").strip()
        description = (data.get("description") or "").strip()
        display_order = int(data.get("display_order", 10))
        if not name:
            return jsonify({"ok": False, "error": "Category name is required."}), 400
        slug = "-".join(name.lower().split())

        cur = conn.execute(
            """INSERT INTO food_categories (name, slug, icon, description, display_order, is_active, created_at)
               VALUES (?, ?, ?, ?, ?, 1, ?)""",
            (name, slug, icon, description, display_order, now_iso()),
        )
        conn.commit()
        return jsonify({"ok": True, "id": cur.lastrowid, "message": f"Category '{name}' created."}), 201
    finally:
        conn.close()


@admin_bp.route("/api/admin/categories/<int:cat_id>", methods=["PUT", "DELETE"])
@admin_required
def api_admin_category_detail(cat_id: int):
    """Update or delete a food category."""
    conn = get_connection()
    try:
        cat = conn.execute("SELECT * FROM food_categories WHERE id = ?", (cat_id,)).fetchone()
        if not cat:
            return jsonify({"ok": False, "error": "Category not found."}), 404

        if request.method == "DELETE":
            used = conn.execute("SELECT COUNT(*) FROM food_items WHERE category_id = ?", (cat_id,)).fetchone()[0]
            if used > 0:
                return jsonify(
                    {
                        "ok": False,
                        "error": f"Cannot delete '{cat['name']}' because {used} food item(s) belong to it.",
                    }
                ), 400
            conn.execute("DELETE FROM food_categories WHERE id = ?", (cat_id,))
            conn.commit()
            return jsonify({"ok": True, "message": "Category deleted."})

        data = request.get_json(silent=True) or {}
        name = (data.get("name") or cat["name"]).strip()
        icon = (data.get("icon") or cat["icon"]).strip()
        description = (data.get("description") or cat["description"]).strip()
        display_order = int(data.get("display_order", cat["display_order"]))
        is_active = 1 if data.get("is_active", cat["is_active"]) else 0
        slug = "-".join(name.lower().split())

        conn.execute(
            """UPDATE food_categories
               SET name = ?, slug = ?, icon = ?, description = ?, display_order = ?, is_active = ?
               WHERE id = ?""",
            (name, slug, icon, description, display_order, is_active, cat_id),
        )
        conn.commit()
        return jsonify({"ok": True, "message": f"Category '{name}' updated."})
    finally:
        conn.close()


@admin_bp.route("/api/admin/staff", methods=["GET", "POST"])
@admin_required
def api_admin_staff():
    """List or create canteen staff accounts."""
    conn = get_connection()
    try:
        if request.method == "GET":
            rows = rows_to_list(
                conn.execute(
                    """SELECT id, username, full_name, role, phone, is_active, last_login, created_at
                       FROM staff_accounts
                       ORDER BY id ASC"""
                ).fetchall()
            )
            return jsonify({"ok": True, "staff": rows})

        data = request.get_json(silent=True) or {}
        username = (data.get("username") or "").strip().lower()
        full_name = (data.get("full_name") or "").strip()
        role = (data.get("role") or "kitchen_staff").strip()
        password = data.get("password") or ""
        phone = (data.get("phone") or "").strip()

        if len(username) < 3 or not full_name or len(password) < 4:
            return jsonify(
                {
                    "ok": False,
                    "error": "Username (>=3 chars), full name, and password (>=4 chars) are required.",
                }
            ), 400
        if role not in ("owner", "kitchen_staff", "cashier"):
            return jsonify({"ok": False, "error": "Invalid staff role."}), 400

        existing = conn.execute("SELECT id FROM staff_accounts WHERE username = ?", (username,)).fetchone()
        if existing:
            return jsonify({"ok": False, "error": "Username already exists."}), 409

        cur = conn.execute(
            """INSERT INTO staff_accounts (username, full_name, role, password_hash, phone, is_active, created_at)
               VALUES (?, ?, ?, ?, ?, 1, ?)""",
            (username, full_name, role, generate_password_hash(password), phone, now_iso()),
        )
        conn.commit()
        return jsonify({"ok": True, "id": cur.lastrowid, "message": f"Staff account '{username}' created."}), 201
    finally:
        conn.close()


@admin_bp.route("/api/admin/staff/<int:staff_id>", methods=["PUT", "DELETE"])
@admin_required
def api_admin_staff_detail(staff_id: int):
    """Update staff status/role/password or remove a staff account."""
    conn = get_connection()
    try:
        staff = conn.execute("SELECT * FROM staff_accounts WHERE id = ?", (staff_id,)).fetchone()
        if not staff:
            return jsonify({"ok": False, "error": "Staff account not found."}), 404

        if request.method == "DELETE":
            conn.execute("DELETE FROM staff_accounts WHERE id = ?", (staff_id,))
            conn.commit()
            return jsonify({"ok": True, "message": "Staff account removed."})

        data = request.get_json(silent=True) or {}
        full_name = (data.get("full_name") or staff["full_name"]).strip()
        role = (data.get("role") or staff["role"]).strip()
        phone = (data.get("phone") or staff["phone"]).strip()
        is_active = 1 if data.get("is_active", staff["is_active"]) else 0
        new_pw = data.get("password") or ""

        if new_pw:
            conn.execute(
                """UPDATE staff_accounts
                   SET full_name = ?, role = ?, phone = ?, is_active = ?, password_hash = ?
                   WHERE id = ?""",
                (full_name, role, phone, is_active, generate_password_hash(new_pw), staff_id),
            )
        else:
            conn.execute(
                """UPDATE staff_accounts
                   SET full_name = ?, role = ?, phone = ?, is_active = ?
                   WHERE id = ?""",
                (full_name, role, phone, is_active, staff_id),
            )
        conn.commit()
        return jsonify({"ok": True, "message": f"Staff '{staff['username']}' updated."})
    finally:
        conn.close()


@admin_bp.route("/api/admin/feedback", methods=["GET"])
@admin_required
def api_admin_feedback():
    """Return student feedback and ratings."""
    conn = get_connection()
    try:
        rows = rows_to_list(
            conn.execute("SELECT * FROM feedback ORDER BY id DESC LIMIT 100").fetchall()
        )
        return jsonify({"ok": True, "feedback": rows})
    finally:
        conn.close()


@admin_bp.route("/api/admin/settings", methods=["GET", "PUT"])
@admin_required
def api_admin_settings():
    """Read or update persisted system settings."""
    conn = get_connection()
    try:
        if request.method == "GET":
            rows = rows_to_list(conn.execute("SELECT * FROM system_settings ORDER BY setting_key").fetchall())
            return jsonify({"ok": True, "settings": rows})

        data = request.get_json(silent=True) or {}
        updates = data.get("settings") or data
        ts = now_iso()
        for key, value in updates.items():
            conn.execute(
                """INSERT INTO system_settings (setting_key, setting_value, updated_at)
                   VALUES (?, ?, ?)
                   ON CONFLICT(setting_key) DO UPDATE SET setting_value = excluded.setting_value, updated_at = excluded.updated_at""",
                (str(key), str(value), ts),
            )
        conn.commit()
        return jsonify({"ok": True, "message": "System settings saved successfully."})
    finally:
        conn.close()
