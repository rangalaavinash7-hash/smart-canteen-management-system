"""Main Flask application entry point for SmartCanteen – BVC Engineering College."""

import os
from flask import Flask, jsonify
from flask_cors import CORS

from database import init_db
from routes.admin_routes import admin_bp
from routes.owner_routes import owner_bp
from routes.payment_routes import payment_bp
from routes.student_routes import student_bp


def create_app(db_path: str | None = None, seed: bool = True) -> Flask:
    """Create and configure the SmartCanteen Flask application."""
    if db_path:
        os.environ["SMARTCANTEEN_DB_PATH"] = str(db_path)

    app = Flask(__name__)
    app.secret_key = os.environ.get("SMARTCANTEEN_SECRET_KEY") or (
        os.urandom(32)
        if os.environ.get("VERCEL")
        else "bvc-smartcanteen-2026-dev-secret-key"
    )
    app.config["JSON_SORT_KEYS"] = False

    # ── CORS ────────────────────────────────────────────────────────────────────
    # Allow API calls from any origin (LAN phones, tablets, other PCs on campus Wi-Fi)
    CORS(
        app,
        resources={r"/api/*": {"origins": "*"}},
        supports_credentials=True,
        allow_headers=["Content-Type", "Authorization"],
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    )

    # Initialize SQLite schema & sample data on startup
    init_db(seed=seed)

    # Register modular blueprints
    app.register_blueprint(student_bp)
    app.register_blueprint(payment_bp)
    app.register_blueprint(owner_bp)
    app.register_blueprint(admin_bp)

    # ── Generic error handlers ──────────────────────────────────────────────────
    @app.errorhandler(404)
    def handle_404(err):
        return jsonify({"ok": False, "error": "Page or endpoint not found."}), 404

    @app.errorhandler(405)
    def handle_405(err):
        return jsonify({"ok": False, "error": "Method not allowed."}), 405

    @app.errorhandler(500)
    def handle_500(err):
        return jsonify({"ok": False, "error": "Internal server error."}), 500

    return app


app = create_app()

if __name__ == "__main__":
    import socket

    port = int(os.environ.get("PORT", 5000))

    # Resolve the machine's LAN IP so we can print the shareable URL
    try:
        lan_ip = socket.gethostbyname(socket.gethostname())
    except Exception:
        lan_ip = "127.0.0.1"

    print("\n" + "=" * 60)
    print("  SmartCanteen – BVC Engineering College, Odalarevu")
    print("  Order Smart • Skip the Queue • Eat Happy!")
    print("=" * 60)
    print(f"  Local URL   :  http://127.0.0.1:{port}/")
    print(f"  Network URL :  http://{lan_ip}:{port}/")
    print(f"  Owner Portal:  http://{lan_ip}:{port}/owner")
    print(f"  Admin Panel :  http://{lan_ip}:{port}/admin")
    print("=" * 60)
    print("  Share the Network URL with any device on the same Wi-Fi!")
    print("=" * 60 + "\n")

    # Bind to 0.0.0.0 so every network interface (LAN, Wi-Fi) can reach the app
    app.run(host="0.0.0.0", port=port, debug=True, use_reloader=False)
