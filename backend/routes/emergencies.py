"""24/7 Emergency Support & Triage endpoints (/api/emergencies)."""

from __future__ import annotations

import secrets

from flask import Blueprint, jsonify, request

from backend.auth_utils import get_current_user, login_required
from backend.database import get_db, row_to_dict, utc_now_iso
from backend.validators import clean_str, get_payload, is_valid_phone

emergencies_bp = Blueprint("emergencies", __name__, url_prefix="/api/emergencies")

VALID_SEVERITIES = {"critical", "urgent", "moderate"}
VALID_STATUSES = {"open", "dispatched", "in_progress", "resolved"}

TRIAGE_GUIDANCE = {
    "critical": (
        "CRITICAL PRIORITY: Keep your pet warm, calm, and minimize movement. "
        "Do not induce vomiting unless directly instructed by a veterinarian. "
        "Call the assigned 24/7 emergency clinic immediately while heading in."
    ),
    "urgent": (
        "URGENT PRIORITY: Monitor breathing and gum color closely and withhold food until "
        "evaluated. An on-call emergency veterinarian has been assigned to your ticket."
    ),
    "moderate": (
        "MODERATE PRIORITY: Keep your pet resting in a quiet area with fresh water unless "
        "vomiting. Our 24/7 triage desk will follow up shortly; escalate immediately if symptoms worsen."
    ),
}


def _generate_ticket_code() -> str:
    return f"EMG-{secrets.token_hex(3).upper()}"


@emergencies_bp.post("")
def create_emergency():
    """Submit a 24/7 pet emergency triage request and auto-assign an on-call emergency vet."""
    user = get_current_user()
    data = get_payload()

    owner_name = clean_str(data.get("owner_name"), 120) or (user["name"] if user else "")
    owner_phone = clean_str(data.get("owner_phone"), 40) or (user["phone"] if user else "")
    pet_name = clean_str(data.get("pet_name"), 100)
    pet_species = clean_str(data.get("pet_species"), 60)
    pet_breed = clean_str(data.get("pet_breed"), 100)
    severity = clean_str(data.get("severity"), 20).lower() or "urgent"
    symptoms = clean_str(data.get("symptoms"), 2000)
    location = clean_str(data.get("location"), 250)

    errors: list[str] = []
    if len(owner_name) < 2:
        errors.append("owner_name is required.")
    if not is_valid_phone(owner_phone):
        errors.append("A valid callback phone number (7 to 15 digits) is required.")
    if not pet_name:
        errors.append("pet_name is required.")
    if not pet_species:
        errors.append("pet_species is required.")
    if severity not in VALID_SEVERITIES:
        errors.append("severity must be one of: critical, urgent, moderate.")
    if len(symptoms) < 5:
        errors.append("Please describe your pet's symptoms (at least 5 characters).")
    if len(location) < 3:
        errors.append("location is required so we can match a nearby 24/7 clinic.")

    if errors:
        return jsonify({"error": "Validation failed", "details": errors}), 400

    db = get_db()
    # Pick best available 24/7 emergency vet
    assigned_vet = db.execute(
        """
        SELECT id, name, clinic_name, phone, location
        FROM vets
        WHERE offers_emergency = 1 AND is_available = 1
        ORDER BY avg_rating DESC, years_experience DESC
        LIMIT 1
        """
    ).fetchone()

    ticket_code = _generate_ticket_code()
    guidance = TRIAGE_GUIDANCE[severity]
    now = utc_now_iso()

    cursor = db.execute(
        """
        INSERT INTO emergency_requests (
            ticket_code, user_id, assigned_vet_id, owner_name, owner_phone,
            pet_name, pet_species, pet_breed, severity, symptoms, location,
            status, triage_guidance, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?)
        """,
        (
            ticket_code,
            user["id"] if user else None,
            assigned_vet["id"] if assigned_vet else None,
            owner_name,
            owner_phone,
            pet_name,
            pet_species,
            pet_breed,
            severity,
            symptoms,
            location,
            guidance,
            now,
            now,
        ),
    )
    db.commit()

    record = row_to_dict(
        db.execute(
            """
            SELECT e.*, v.name AS assigned_vet_name, v.clinic_name AS assigned_clinic_name,
                   v.phone AS assigned_clinic_phone, v.location AS assigned_clinic_location
            FROM emergency_requests e
            LEFT JOIN vets v ON v.id = e.assigned_vet_id
            WHERE e.id = ?
            """,
            (cursor.lastrowid,),
        ).fetchone()
    )
    return jsonify({"message": "Emergency triage ticket created.", "emergency": record}), 201


@emergencies_bp.get("")
@login_required(roles=("vet", "clinic_manager", "staff", "admin"))
def list_emergencies():
    """List 24/7 emergency triage tickets (vet/staff/admin only)."""
    db = get_db()
    clauses: list[str] = []
    params: list = []

    status = clean_str(request.args.get("status"), 20).lower()
    if status:
        clauses.append("e.status = ?")
        params.append(status)

    severity = clean_str(request.args.get("severity"), 20).lower()
    if severity:
        clauses.append("e.severity = ?")
        params.append(severity)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = db.execute(
        f"""
        SELECT e.*, v.name AS assigned_vet_name, v.clinic_name AS assigned_clinic_name,
               v.phone AS assigned_clinic_phone
        FROM emergency_requests e
        LEFT JOIN vets v ON v.id = e.assigned_vet_id
        {where_sql}
        ORDER BY
            CASE e.severity WHEN 'critical' THEN 1 WHEN 'urgent' THEN 2 ELSE 3 END,
            e.created_at DESC
        """,
        params,
    ).fetchall()
    return jsonify({"count": len(rows), "emergencies": [dict(r) for r in rows]}), 200


@emergencies_bp.get("/<ticket_key>")
def get_emergency(ticket_key: str):
    """Look up an emergency triage ticket by numeric ID or ticket_code."""
    db = get_db()
    if ticket_key.isdigit():
        row = db.execute(
            """
            SELECT e.*, v.name AS assigned_vet_name, v.clinic_name AS assigned_clinic_name,
                   v.phone AS assigned_clinic_phone, v.location AS assigned_clinic_location
            FROM emergency_requests e
            LEFT JOIN vets v ON v.id = e.assigned_vet_id
            WHERE e.id = ?
            """,
            (int(ticket_key),),
        ).fetchone()
    else:
        row = db.execute(
            """
            SELECT e.*, v.name AS assigned_vet_name, v.clinic_name AS assigned_clinic_name,
                   v.phone AS assigned_clinic_phone, v.location AS assigned_clinic_location
            FROM emergency_requests e
            LEFT JOIN vets v ON v.id = e.assigned_vet_id
            WHERE e.ticket_code = ?
            """,
            (ticket_key.upper(),),
        ).fetchone()

    if not row:
        return jsonify({"error": "Emergency ticket not found."}), 404
    return jsonify({"emergency": dict(row)}), 200


@emergencies_bp.patch("/<int:emergency_id>")
@login_required(roles=("vet", "clinic_manager", "staff", "admin"))
def update_emergency(emergency_id: int):
    """Update triage status or reassign an emergency ticket (vet/staff/admin only)."""
    db = get_db()
    existing = db.execute(
        "SELECT * FROM emergency_requests WHERE id = ?", (emergency_id,)
    ).fetchone()
    if not existing:
        return jsonify({"error": "Emergency ticket not found."}), 404

    data = get_payload()
    new_status = clean_str(data.get("status"), 20).lower() if "status" in data else existing["status"]
    if new_status not in VALID_STATUSES:
        return (
            jsonify(
                {"error": f"status must be one of: {', '.join(sorted(VALID_STATUSES))}."}
            ),
            400,
        )

    assigned_vet_id = existing["assigned_vet_id"]
    if "assigned_vet_id" in data and data["assigned_vet_id"] is not None:
        try:
            vid = int(data["assigned_vet_id"])
            vet = db.execute("SELECT id FROM vets WHERE id = ?", (vid,)).fetchone()
            if not vet:
                return jsonify({"error": "Assigned veterinarian not found."}), 404
            assigned_vet_id = vid
        except (TypeError, ValueError):
            return jsonify({"error": "assigned_vet_id must be an integer."}), 400

    db.execute(
        """
        UPDATE emergency_requests
        SET status = ?, assigned_vet_id = ?, updated_at = ?
        WHERE id = ?
        """,
        (new_status, assigned_vet_id, utc_now_iso(), emergency_id),
    )
    db.commit()

    updated = row_to_dict(
        db.execute(
            """
            SELECT e.*, v.name AS assigned_vet_name, v.clinic_name AS assigned_clinic_name,
                   v.phone AS assigned_clinic_phone
            FROM emergency_requests e
            LEFT JOIN vets v ON v.id = e.assigned_vet_id
            WHERE e.id = ?
            """,
            (emergency_id,),
        ).fetchone()
    )
    return jsonify({"message": "Emergency ticket updated.", "emergency": updated}), 200
