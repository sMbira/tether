"""Contact Us form & support inquiry endpoints (/api/contact)."""

from __future__ import annotations

from flask import Blueprint, jsonify, redirect, request

from backend.auth_utils import login_required
from backend.database import get_db, row_to_dict, utc_now_iso
from backend.validators import clean_str, get_payload, is_valid_email

contact_bp = Blueprint("contact", __name__, url_prefix="/api/contact")

VALID_STATUSES = {"new", "read", "resolved"}


@contact_bp.post("")
def submit_contact():
    """Accept a Contact Us submission via JSON (AJAX) or standard HTML form POST."""
    data = get_payload()
    name = clean_str(data.get("name"), 120)
    email = clean_str(data.get("email"), 254).lower()
    subject = clean_str(data.get("subject"), 200)
    message = clean_str(data.get("message"), 4000)

    errors: list[str] = []
    if len(name) < 2:
        errors.append("Name must be at least 2 characters.")
    if not is_valid_email(email):
        errors.append("A valid email address is required.")
    if len(subject) < 2:
        errors.append("Subject is required.")
    if len(message) < 5:
        errors.append("Message must be at least 5 characters.")

    if errors:
        return jsonify({"error": "Validation failed", "details": errors}), 400

    db = get_db()
    now = utc_now_iso()
    cursor = db.execute(
        """
        INSERT INTO contact_messages (name, email, subject, message, status, created_at)
        VALUES (?, ?, ?, ?, 'new', ?)
        """,
        (name, email, subject, message, now),
    )
    db.commit()

    record = row_to_dict(
        db.execute("SELECT * FROM contact_messages WHERE id = ?", (cursor.lastrowid,)).fetchone()
    )

    # Support non-JS browser form submission gracefully while defaulting to JSON for API/fetch
    wants_html = (
        not request.is_json
        and "application/json" not in request.headers.get("Accept", "")
        and "text/html" in request.headers.get("Accept", "")
    )
    if wants_html:
        return redirect(f"/contact.html?submitted=1&ticket={record['id']}")

    return (
        jsonify(
            {
                "message": "Thank you for contacting Tether! We have received your message.",
                "submission": record,
            }
        ),
        201,
    )


@contact_bp.get("")
@login_required(roles=("admin", "clinic_manager", "staff"))
def list_contacts():
    """List submitted contact messages (admin/staff only)."""
    db = get_db()
    status = clean_str(request.args.get("status"), 20).lower()
    if status:
        rows = db.execute(
            "SELECT * FROM contact_messages WHERE status = ? ORDER BY created_at DESC, id DESC",
            (status,),
        ).fetchall()
    else:
        rows = db.execute(
            "SELECT * FROM contact_messages ORDER BY created_at DESC, id DESC"
        ).fetchall()
    return jsonify({"count": len(rows), "messages": [dict(r) for r in rows]}), 200


@contact_bp.patch("/<int:message_id>")
@login_required(roles=("admin", "clinic_manager", "staff"))
def update_contact_status(message_id: int):
    """Mark a contact message as new, read, or resolved (admin/staff only)."""
    db = get_db()
    existing = db.execute(
        "SELECT * FROM contact_messages WHERE id = ?", (message_id,)
    ).fetchone()
    if not existing:
        return jsonify({"error": "Contact message not found."}), 404

    data = get_payload()
    status = clean_str(data.get("status"), 20).lower()
    if status not in VALID_STATUSES:
        return (
            jsonify({"error": f"status must be one of: {', '.join(sorted(VALID_STATUSES))}."}),
            400,
        )

    db.execute("UPDATE contact_messages SET status = ? WHERE id = ?", (status, message_id))
    db.commit()
    updated = row_to_dict(
        db.execute("SELECT * FROM contact_messages WHERE id = ?", (message_id,)).fetchone()
    )
    return jsonify({"message": "Contact message updated.", "submission": updated}), 200
