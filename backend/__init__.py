"""Flask application factory for the Tether veterinary platform backend."""

from __future__ import annotations

from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from backend.config import BASE_DIR, Config
from backend.database import close_db, init_db
from backend.routes import ALL_BLUEPRINTS

STATIC_HTML_FILES = {
    "index.html",
    "services.html",
    "about.html",
    "contact.html",
    "vets.html",
    "appointments.html",
    "resources.html",
    "emergency.html",
    "account.html",
    "admin.html",
    "records.html",
    "customer-login.html",
    "admin-login.html",
    "clinic-manager-login.html",
    "finance-login.html",
    "staff-login.html",
    "supplier-login.html",
}
STATIC_ASSET_FILES = {"styles.css", "tether-app.js"}


def create_app(config_class: type[Config] | None = None, config_overrides: dict | None = None) -> Flask:
    """Create and configure the Tether Flask application."""
    app = Flask(__name__, static_folder=None)
    app.config.from_object(config_class or Config)
    if config_overrides:
        app.config.update(config_overrides)

    app.teardown_appcontext(close_db)
    init_db(app)

    for bp in ALL_BLUEPRINTS:
        app.register_blueprint(bp)

    # Lightweight CORS support for API requests
    @app.after_request
    def add_cors_headers(response):
        if request.path.startswith("/api/"):
            response.headers["Access-Control-Allow-Origin"] = app.config.get("CORS_ALLOW_ORIGIN", "*")
            response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
        return response

    @app.before_request
    def handle_options_preflight():
        if request.method == "OPTIONS" and request.path.startswith("/api/"):
            return ("", 204)
        return None

    # Serve existing Tether static frontend directly from the project root
    frontend_root = Path(BASE_DIR)

    @app.get("/")
    def serve_index():
        return send_from_directory(frontend_root, "index.html")

    @app.get("/<path:filename>")
    def serve_frontend_asset(filename: str):
        if filename.startswith("api/"):
            return jsonify({"error": "API endpoint not found."}), 404
        if filename in STATIC_HTML_FILES or filename in STATIC_ASSET_FILES:
            return send_from_directory(frontend_root, filename)
        if "/" not in filename and "\\" not in filename and filename.endswith(".html"):
            candidate = frontend_root / filename
            if candidate.is_file():
                return send_from_directory(frontend_root, filename)
        if filename.startswith("images/"):
            rel = filename[len("images/") :]
            return send_from_directory(frontend_root / "images", rel)
        return jsonify({"error": "Resource not found."}), 404

    # Consistent JSON error responses for /api/* routes
    @app.errorhandler(404)
    def handle_404(_err):
        return jsonify({"error": "Not found."}), 404

    @app.errorhandler(405)
    def handle_405(_err):
        return jsonify({"error": "Method not allowed."}), 405

    @app.errorhandler(500)
    def handle_500(_err):
        return jsonify({"error": "Internal server error."}), 500

    return app
