"""Input validation and parsing helpers for Tether API endpoints."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from flask import request

EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@"
    r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+"
    r"[A-Za-z]{2,24}$"
)
PHONE_ALLOWED_RE = re.compile(r"^\+?[0-9\s().-]+$")
PHONE_DIGITS_RE = re.compile(r"\d")
PASSWORD_UPPER_RE = re.compile(r"[A-Z]")
PASSWORD_LOWER_RE = re.compile(r"[a-z]")
PASSWORD_DIGIT_RE = re.compile(r"\d")
PASSWORD_SPECIAL_RE = re.compile(r"[^A-Za-z0-9\s]")
SLUG_RE = re.compile(r"[^a-z0-9]+")


def get_payload() -> dict[str, Any]:
    """Return request payload from JSON body or form data."""
    if request.is_json:
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}
    if request.form:
        return request.form.to_dict()
    return {}


def clean_str(value: Any, max_len: int = 2000) -> str:
    """Convert value to a trimmed string bounded to max_len characters."""
    if value is None:
        return ""
    return str(value).strip()[:max_len]


def is_valid_email(email: str) -> bool:
    """Validate email format (local part, domain labels, valid TLD, no consecutive dots)."""
    if not email or len(email) > 254:
        return False
    if ".." in email:
        return False
    local = email.split("@", 1)[0]
    if local.startswith(".") or local.endswith("."):
        return False
    return bool(EMAIL_RE.match(email))


def is_valid_phone(phone: str) -> bool:
    """Validate phone number (7-15 digits, optional leading '+', standard separators only)."""
    cleaned = clean_str(phone, 40)
    if not cleaned:
        return False
    if not PHONE_ALLOWED_RE.match(cleaned):
        return False
    # Check balanced parentheses if any
    if cleaned.count("(") != cleaned.count(")"):
        return False
    digits = PHONE_DIGITS_RE.findall(cleaned)
    return 7 <= len(digits) <= 15


def validate_password_strength(password: str) -> list[str]:
    """Return a list of password policy errors (empty list means strong & valid)."""
    errors: list[str] = []
    if not isinstance(password, str) or len(password) < 8:
        errors.append("Password must be at least 8 characters long.")
    if isinstance(password, str) and len(password) > 128:
        errors.append("Password cannot exceed 128 characters.")
    if isinstance(password, str) and any(ch.isspace() for ch in password):
        errors.append("Password cannot contain spaces.")
    if not PASSWORD_UPPER_RE.search(password or ""):
        errors.append("Password must include at least one uppercase letter (A-Z).")
    if not PASSWORD_LOWER_RE.search(password or ""):
        errors.append("Password must include at least one lowercase letter (a-z).")
    if not PASSWORD_DIGIT_RE.search(password or ""):
        errors.append("Password must include at least one number (0-9).")
    if not PASSWORD_SPECIAL_RE.search(password or ""):
        errors.append("Password must include at least one special character (e.g. !@#$%).")
    return errors


def parse_bool_query(value: str | None) -> bool | None:
    """Parse an optional boolean query parameter."""
    if value is None or value == "":
        return None
    lowered = value.strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off"}:
        return False
    return None


def parse_iso_datetime(value: str) -> datetime | None:
    """Parse an ISO-8601 datetime string (accepts trailing Z)."""
    if not value:
        return None
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        return None


def slugify(text: str) -> str:
    """Generate a URL-friendly slug from arbitrary text."""
    slug = SLUG_RE.sub("-", text.lower()).strip("-")
    return slug or "resource"
