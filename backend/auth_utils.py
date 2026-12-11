"""Authentication helpers using Werkzeug password hashes and signed tokens."""

from __future__ import annotations

from functools import wraps
from typing import Any, Callable

from flask import current_app, g, jsonify, request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

from backend.database import get_db, row_to_dict

TOKEN_SALT = "tether-auth-token-v1"


def hash_password(password: str) -> str:
    """Hash a plaintext password securely."""
    return generate_password_hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Verify a plaintext password against a stored hash."""
    return check_password_hash(password_hash, password)


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt=TOKEN_SALT)


def generate_auth_token(user_id: int, role: str) -> str:
    """Create a signed bearer token carrying the user's ID and role."""
    return _serializer().dumps({"uid": user_id, "role": role})


def decode_auth_token(token: str) -> dict[str, Any] | None:
    """Decode and validate a signed bearer token."""
    try:
        max_age = current_app.config.get("TOKEN_MAX_AGE_SECONDS", 60 * 60 * 24 * 7)
        data = _serializer().loads(token, max_age=max_age)
        if isinstance(data, dict) and "uid" in data:
            return data
        return None
    except (BadSignature, SignatureExpired):
        return None


def extract_bearer_token() -> str | None:
    """Extract a Bearer token from the Authorization header if present."""
    header = request.headers.get("Authorization", "").strip()
    if not header:
        return None
    parts = header.split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return None


def get_current_user() -> dict[str, Any] | None:
    """Return the authenticated user dict if a valid Bearer token was supplied."""
    if hasattr(g, "current_user"):
        return g.current_user

    token = extract_bearer_token()
    if not token:
        g.current_user = None
        return None

    payload = decode_auth_token(token)
    if not payload:
        g.current_user = None
        return None

    db = get_db()
    user = db.execute(
        "SELECT id, name, email, phone, role, created_at FROM users WHERE id = ?",
        (payload["uid"],),
    ).fetchone()
    g.current_user = row_to_dict(user)
    return g.current_user


def login_required(roles: tuple[str, ...] | None = None) -> Callable:
    """Decorator enforcing Bearer token authentication and optional role restriction."""

    def decorator(fn: Callable) -> Callable:
        @wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            user = get_current_user()
            if not user:
                return jsonify({"error": "Authentication required. Provide a valid Bearer token."}), 401
            if roles and user["role"] not in roles:
                return jsonify(
                    {"error": f"Forbidden. Requires one of roles: {', '.join(roles)}."}
                ), 403
            return fn(*args, **kwargs)

        return wrapper

    return decorator
