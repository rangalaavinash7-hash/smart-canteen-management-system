"""Shared utility helpers, authentication decorators, QR generation, and business logic."""

import base64
import io
import re
import secrets
from functools import wraps
from typing import Any

import qrcode
from flask import jsonify, session

from database import get_connection, now_iso, today_str


def row_to_dict(row: Any) -> dict[str, Any] | None:
    """Convert a sqlite3.Row into a plain Python dictionary."""
    if row is None:
        return None
    return dict(row)


def rows_to_list(rows: list[Any]) -> list[dict[str, Any]]:
    """Convert a list of sqlite3.Row objects into a list of dicts."""
    return [dict(r) for r in rows]


def staff_required(fn):
    """Require an authenticated staff or admin session for owner endpoints."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("staff_user") and not session.get("admin_user"):
            return jsonify({"ok": False, "error": "Staff authentication required."}), 401
        return fn(*args, **kwargs)
    return wrapper


def admin_required(fn):
    """Require an authenticated admin session for admin endpoints."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("admin_user"):
            return jsonify({"ok": False, "error": "Admin authentication required."}), 401
        return fn(*args, **kwargs)
    return wrapper


def get_settings_dict(conn=None) -> dict[str, str]:
    """Load all system_settings rows as a key-value dictionary."""
    close_after = False
    if conn is None:
        conn = get_connection()
        close_after = True
    try:
        rows = conn.execute("SELECT setting_key, setting_value FROM system_settings").fetchall()
        return {r["setting_key"]: r["setting_value"] for r in rows}
    finally:
        if close_after:
            conn.close()


def generate_order_uid() -> str:
    """Generate a unique readable order ID such as SC-20261125-4F9A."""
    date_part = now_iso()[:10].replace("-", "")
    rand_part = secrets.token_hex(2).upper()
    return f"SC-{date_part}-{rand_part}"


def generate_daily_token(conn, pickup_date: str) -> str:
    """Generate a sequential daily digital pickup token like BVC-101."""
    row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM orders WHERE pickup_date = ?",
        (pickup_date,),
    ).fetchone()
    next_num = 101 + (row["cnt"] if row else 0)
    return f"BVC-{next_num}"


def generate_qr_base64(payload: str) -> str:
    """Render a QR code PNG encoded as a base64 data URI."""
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#071426", back_color="#ffffff")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def create_notification(
    conn,
    order_id: int | None,
    order_uid: str | None,
    recipient_type: str,
    title: str,
    message: str,
    event_type: str,
) -> None:
    """Persist an in-app notification event in SQLite."""
    conn.execute(
        """INSERT INTO notifications (
               order_id, order_uid, recipient_type, title, message, event_type, is_read, created_at
           ) VALUES (?, ?, ?, ?, ?, ?, 0, ?)""",
        (order_id, order_uid, recipient_type, title, message, event_type, now_iso()),
    )


def validate_phone(phone: str) -> bool:
    """Validate an Indian 10-digit mobile number (with optional +91/0 prefix)."""
    cleaned = re.sub(r"[\s\-()]", "", phone or "")
    if cleaned.startswith("+91"):
        cleaned = cleaned[3:]
    elif cleaned.startswith("0") and len(cleaned) == 11:
        cleaned = cleaned[1:]
    return bool(re.fullmatch(r"[6-9]\d{9}", cleaned))


def get_slots_with_availability(conn, pickup_date: str | None = None) -> list[dict[str, Any]]:
    """Return active pickup slots enriched with booked count and remaining capacity."""
    target_date = pickup_date or today_str()
    slots = conn.execute(
        """SELECT s.*,
                  COALESCE((
                      SELECT COUNT(*)
                      FROM orders o
                      WHERE o.slot_id = s.id
                        AND o.pickup_date = ?
                        AND o.order_status != 'Cancelled'
                  ), 0) AS booked_count
           FROM pickup_slots s
           WHERE s.is_active = 1
           ORDER BY s.start_time ASC""",
        (target_date,),
    ).fetchall()

    enriched = []
    for row in slots:
        item = dict(row)
        remaining = max(0, item["max_capacity"] - item["booked_count"])
        item["remaining_capacity"] = remaining
        item["is_full"] = remaining <= 0
        item["utilization_pct"] = (
            round((item["booked_count"] / item["max_capacity"]) * 100)
            if item["max_capacity"] > 0
            else 100
        )
        enriched.append(item)
    return enriched


def suggest_alternative_slot(slots: list[dict[str, Any]], full_slot_id: int) -> dict[str, Any] | None:
    """Find the closest non-full pickup slot to suggest when the chosen slot is full."""
    available = [s for s in slots if not s["is_full"] and s["id"] != full_slot_id]
    if not available:
        return None
    # Prefer slots after the requested one first, otherwise earliest available
    after = [s for s in available if s["id"] > full_slot_id]
    return after[0] if after else available[0]
