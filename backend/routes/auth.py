"""Authentication & user profile endpoints (/api/auth)."""

from __future__ import annotations

import sqlite3

from flask import Blueprint, jsonify

from backend.auth_utils import (
    generate_auth_token,
    get_current_user,
    hash_password,
    login_required,
    verify_password,
)
from backend.database import get_db, row_to_dict, utc_now_iso
from backend.validators import (
    clean_str,
    get_payload,
    is_valid_email,
    is_valid_phone,
    validate_password_strength,
)

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")

ALLOWED_SELF_ROLES = {"pet_owner", "vet"}


@auth_bp.post("/register")
def register():
    """Register a new pet owner or veterinarian account."""
    data = get_payload()
    name = clean_str(data.get("name"), 120)
    email = clean_str(data.get("email"), 254).lower()
    phone = clean_str(data.get("phone"), 40)
    password = str(data.get("password") or "")
    role = clean_str(data.get("role"), 20).lower() or "pet_owner"

    errors: list[str] = []
    if len(name) < 2:
        errors.append("Name must be at least 2 characters.")
    if not is_valid_email(email):
        errors.append("A valid email address is required.")
    if phone and not is_valid_phone(phone):
        errors.append("Phone number must contain 7 to 15 digits and only valid phone symbols (+, -, spaces, parentheses).")
    errors.extend(validate_password_strength(password))
    if role not in ALLOWED_SELF_ROLES:
        errors.append("Role must be 'pet_owner' or 'vet'.")
    if errors:
        return jsonify({"error": "Validation failed", "details": errors}), 400

    db = get_db()
    now = utc_now_iso()
    try:
        cursor = db.execute(
            """
            INSERT INTO users (name, email, phone, password_hash, role, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (name, email, phone, hash_password(password), role, now),
        )
        db.commit()
    except sqlite3.IntegrityError:
        return jsonify({"error": "An account with this email already exists."}), 409

    user_id = int(cursor.lastrowid)
    user = row_to_dict(
        db.execute(
            "SELECT id, name, email, phone, role, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    )
    token = generate_auth_token(user_id, role)
    return jsonify({"message": "Account created successfully.", "token": token, "user": user}), 201


@auth_bp.post("/login")
def login():
    """Authenticate with email and password and receive a Bearer token."""
    data = get_payload()
    email = clean_str(data.get("email"), 254).lower()
    password = str(data.get("password") or "")

    if not is_valid_email(email):
        return jsonify({"error": "Please enter a valid email address."}), 400
    if not password:
        return jsonify({"error": "Password is required."}), 400

    db = get_db()
    user_row = db.execute(
        "SELECT id, name, email, phone, password_hash, role, created_at FROM users WHERE email = ?",
        (email,),
    ).fetchone()

    if not user_row or not verify_password(user_row["password_hash"], password):
        return jsonify({"error": "Invalid email or password."}), 401

    user = {
        "id": user_row["id"],
        "name": user_row["name"],
        "email": user_row["email"],
        "phone": user_row["phone"],
        "role": user_row["role"],
        "created_at": user_row["created_at"],
    }
    token = generate_auth_token(user["id"], user["role"])
    return jsonify({"message": "Login successful.", "token": token, "user": user}), 200


@auth_bp.get("/me")
@login_required()
def me():
    """Return the authenticated user's profile."""
    return jsonify({"user": get_current_user()}), 200
