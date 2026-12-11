"""Appointment Scheduling, Doctor Assignment, Finance Payment Links, Receipts & Progress (/api/appointments)."""

from __future__ import annotations

import json
import secrets

from flask import Blueprint, Response, current_app, jsonify, request

from backend.auth_utils import get_current_user, login_required
from backend.database import (
    get_accessible_pet_ids,
    get_db,
    row_to_dict,
    user_has_pet_access,
    utc_now_iso,
)
from backend.receipts import build_receipt_payload, render_receipt_html, render_receipt_text
from backend.validators import (
    clean_str,
    get_payload,
    is_valid_email,
    is_valid_phone,
    parse_iso_datetime,
)

appointments_bp = Blueprint("appointments", __name__, url_prefix="/api/appointments")

VALID_SERVICE_TYPES = {"in_clinic", "telemedicine", "home_visit"}
VALID_STATUSES = {"pending", "confirmed", "completed", "cancelled"}
VALID_PAYMENT_METHODS = {"card", "mpesa", "bank_transfer", "cash"}

CLINIC_MANAGER_ROLES = ("admin", "clinic_manager", "staff")
FINANCE_ROLES = ("admin", "finance_manager")
ALL_STAFF_ROLES = {"vet", "staff", "clinic_manager", "finance_manager", "admin"}


def _generate_ref_code() -> str:
    return f"TTH-{secrets.token_hex(3).upper()}"


def _generate_receipt_number(prefix: str) -> str:
    return f"RCP-{prefix}-{secrets.token_hex(3).upper()}"


def _generate_payment_token(prefix: str) -> str:
    return f"PAY-{prefix}-{secrets.token_hex(4).upper()}"


def _derive_stage(appt: dict) -> str:
    if appt.get("status") == "cancelled":
        return "cancelled"
    stage = (appt.get("workflow_stage") or "").strip()
    if stage:
        return stage
    if appt.get("payment_status") == "fully_paid":
        return "fully_paid"
    if appt.get("payment_status") == "booking_paid":
        return "booking_paid"
    return "requested"


def build_appointment_progress(appt: dict) -> dict:
    """Build structured 6-step progress tracker + customer-facing payment link flags."""
    stage = _derive_stage(appt)
    stage_order = {
        "requested": 1,
        "doctor_assigned": 2,
        "booking_link_sent": 3,
        "booking_paid": 4,
        "full_link_sent": 5,
        "fully_paid": 6,
        "cancelled": 0,
    }
    step_num = stage_order.get(stage, 1)

    stage_labels = {
        "requested": "Booking Requested (Awaiting Clinic Manager)",
        "doctor_assigned": "Doctor Assigned (Awaiting Finance Payment Link)",
        "booking_link_sent": "Booking Fee Payment Link Ready",
        "booking_paid": "Booking Confirmed & Fee Paid",
        "full_link_sent": "Full Payment Link Ready",
        "fully_paid": "Paid in Full",
        "cancelled": "Cancelled",
    }

    next_hints = {
        "requested": "Waiting for the Clinic Manager to review your request and assign a veterinarian.",
        "doctor_assigned": f"{appt.get('vet_name', 'Your doctor')} has been assigned. Waiting for the Finance Manager to verify fees and send your Booking Fee payment link.",
        "booking_link_sent": "Finance has sent your Booking Fee payment link! Use the payment link below to pay and receive your Booking Fee Receipt.",
        "booking_paid": "Your slot is confirmed and your Booking Fee Receipt is ready. Waiting for the Finance Manager to send the Full Balance payment link.",
        "full_link_sent": "Finance has sent your Full Balance payment link! Complete payment below to unlock your Full Payment Receipt.",
        "fully_paid": "Paid in full! Both your Booking Fee Receipt and Full Payment Receipt are available for download.",
        "cancelled": "This appointment has been cancelled.",
    }

    steps = [
        {
            "key": "requested",
            "label": "Booking Requested",
            "done": step_num >= 1,
            "active": stage == "requested",
            "timestamp": appt.get("created_at") or "",
        },
        {
            "key": "doctor_assigned",
            "label": "Doctor Assigned",
            "done": step_num >= 2,
            "active": stage == "doctor_assigned",
            "timestamp": appt.get("doctor_assigned_at") or "",
        },
        {
            "key": "booking_link_sent",
            "label": "Booking Link Sent",
            "done": step_num >= 3,
            "active": stage == "booking_link_sent",
            "timestamp": appt.get("booking_link_sent_at") or "",
        },
        {
            "key": "booking_paid",
            "label": "Booking Fee Paid",
            "done": step_num >= 4,
            "active": stage == "booking_paid",
            "timestamp": appt.get("booking_paid_at") or "",
        },
        {
            "key": "full_link_sent",
            "label": "Full Payment Link Sent",
            "done": step_num >= 5,
            "active": stage == "full_link_sent",
            "timestamp": appt.get("full_link_sent_at") or "",
        },
        {
            "key": "fully_paid",
            "label": "Paid in Full",
            "done": step_num >= 6,
            "active": stage == "fully_paid",
            "timestamp": appt.get("full_paid_at") or "",
        },
    ]

    booking_link_ready = (
        stage == "booking_link_sent"
        and bool(appt.get("booking_link_sent_at"))
        and appt.get("payment_status") == "unpaid"
    )
    full_link_ready = (
        stage == "full_link_sent"
        and bool(appt.get("full_link_sent_at"))
        and appt.get("payment_status") == "booking_paid"
    )

    return {
        "stage": stage,
        "stage_label": stage_labels.get(stage, stage),
        "current_step": step_num,
        "total_steps": 6,
        "percent": 0 if stage == "cancelled" else int(round((step_num / 6) * 100)),
        "next_action_hint": next_hints.get(stage, ""),
        "booking_link_ready": booking_link_ready,
        "full_link_ready": full_link_ready,
        "steps": steps,
    }


def _enrich_appointment(row) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    d["workflow_stage"] = _derive_stage(d)
    d["progress"] = build_appointment_progress(d)
    # Only expose payment URLs if Finance actually sent them
    if not d.get("booking_link_sent_at"):
        d["booking_payment_url"] = ""
    if not d.get("full_link_sent_at"):
        d["full_payment_url"] = ""
    return d


def _fetch_appointment_detail(db, appointment_id: int) -> dict | None:
    row = db.execute(
        """
        SELECT a.*, v.name AS vet_name, v.clinic_name, v.consultation_fee AS vet_consultation_fee,
               cm.name AS assigned_by_name, fm.name AS finance_approved_by_name
        FROM appointments a
        JOIN vets v ON v.id = a.vet_id
        LEFT JOIN users cm ON cm.id = a.assigned_by_user_id
        LEFT JOIN users fm ON fm.id = a.finance_approved_by
        WHERE a.id = ?
        """,
        (appointment_id,),
    ).fetchone()
    return _enrich_appointment(row)


def _can_access_appointment(db, user: dict, appointment: dict) -> bool:
    if user["role"] in ALL_STAFF_ROLES:
        return True
    if appointment["user_id"] == user["id"] or appointment["owner_email"].lower() == user["email"].lower():
        return True
    accessible = set(get_accessible_pet_ids(db, user["id"]))
    if appointment.get("pet_id") and int(appointment["pet_id"]) in accessible:
        return True
    try:
        linked_ids = json.loads(appointment.get("pet_ids_json") or "[]")
        if any(int(pid) in accessible for pid in linked_ids):
            return True
    except (TypeError, ValueError):
        pass
    return False


@appointments_bp.get("/fee-quote")
def fee_quote():
    """Return transparent booking fee + consultation fee breakdown for a vet (supports multi-pet ?pets_count=N)."""
    vet_id_raw = request.args.get("vet_id")
    try:
        pets_count = max(1, min(10, int(request.args.get("pets_count", "1"))))
    except ValueError:
        pets_count = 1
    booking_fee = round(float(current_app.config.get("BOOKING_FEE_AMOUNT", 15.0)), 2)

    if not vet_id_raw:
        return jsonify({"booking_fee": booking_fee, "pets_count": pets_count}), 200

    try:
        vet_id = int(vet_id_raw)
    except ValueError:
        return jsonify({"error": "vet_id must be an integer."}), 400

    db = get_db()
    vet = db.execute("SELECT id, name, clinic_name, consultation_fee FROM vets WHERE id = ?", (vet_id,)).fetchone()
    if not vet:
        return jsonify({"error": "Veterinarian not found."}), 404

    per_pet_consult = round(float(vet["consultation_fee"]), 2)
    consultation_fee = round(per_pet_consult * pets_count, 2)
    return (
        jsonify(
            {
                "vet_id": vet["id"],
                "vet_name": vet["name"],
                "clinic_name": vet["clinic_name"],
                "pets_count": pets_count,
                "per_pet_consultation_fee": per_pet_consult,
                "booking_fee": booking_fee,
                "consultation_fee": consultation_fee,
                "total_amount": round(booking_fee + consultation_fee, 2),
            }
        ),
        200,
    )


@appointments_bp.post("")
@login_required()
def create_appointment():
    """Submit a booking request (Step 1: requested). Clinic Manager assigns doctor -> Finance sends payment link."""
    user = get_current_user()
    data = get_payload()
    db = get_db()

    errors: list[str] = []

    service_type = clean_str(data.get("service_type"), 30).lower() or "in_clinic"
    if service_type not in VALID_SERVICE_TYPES:
        errors.append("service_type must be one of: in_clinic, telemedicine, home_visit.")

    payment_method = clean_str(data.get("payment_method"), 30).lower() or "card"
    if payment_method not in VALID_PAYMENT_METHODS:
        errors.append(
            f"payment_method must be one of: {', '.join(sorted(VALID_PAYMENT_METHODS))}."
        )

    scheduled_raw = clean_str(data.get("scheduled_at"), 64)
    scheduled_dt = parse_iso_datetime(scheduled_raw)
    if not scheduled_dt:
        errors.append("scheduled_at must be a valid ISO-8601 date/time (e.g. 2026-12-20T14:30:00).")

    # Preferred vet_id (optional: if omitted, picks first eligible vet as tentative preference until Clinic Manager assigns)
    vet = None
    raw_vet_id = data.get("vet_id")
    if raw_vet_id is not None and str(raw_vet_id).strip() != "":
        try:
            vet_id = int(raw_vet_id)
            vet = db.execute("SELECT * FROM vets WHERE id = ?", (vet_id,)).fetchone()
            if not vet:
                return jsonify({"error": "Selected veterinarian not found."}), 404
        except (TypeError, ValueError):
            errors.append("vet_id must be a valid integer.")
    else:
        cap_col = (
            "offers_telemedicine = 1"
            if service_type == "telemedicine"
            else "offers_home_visits = 1"
            if service_type == "home_visit"
            else "1 = 1"
        )
        vet = db.execute(
            f"SELECT * FROM vets WHERE is_available = 1 AND {cap_col} ORDER BY avg_rating DESC, id ASC LIMIT 1"
        ).fetchone()
        if not vet:
            return jsonify({"error": "No available veterinarian found for that service type."}), 404

    # Resolve single OR multiple pets
    selected_pets: list[dict] = []
    linked_pet_ids: list[int] = []

    raw_pet_ids = data.get("pet_ids")
    if isinstance(raw_pet_ids, list) and raw_pet_ids:
        for raw_pid in raw_pet_ids:
            try:
                pid = int(raw_pid)
            except (TypeError, ValueError):
                errors.append("Every pet_id in pet_ids must be an integer.")
                continue
            if pid in linked_pet_ids:
                continue
            p_row = db.execute("SELECT * FROM pets WHERE id = ?", (pid,)).fetchone()
            if not p_row:
                errors.append(f"Selected pet_id {pid} was not found.")
                continue
            if not user_has_pet_access(db, user, pid):
                return jsonify({"error": "Cannot book an appointment for another user's pet."}), 403
            linked_pet_ids.append(pid)
            selected_pets.append(
                {
                    "pet_id": pid,
                    "name": p_row["name"],
                    "species": p_row["species"],
                    "breed": p_row["breed"] or "",
                    "caretaker_label": p_row["caretaker_label"] or "",
                }
            )

    if data.get("pet_id") is not None and data.get("pet_id") != "":
        try:
            pid = int(data.get("pet_id"))
            if pid not in linked_pet_ids:
                p_row = db.execute("SELECT * FROM pets WHERE id = ?", (pid,)).fetchone()
                if not p_row:
                    errors.append("Selected pet_id was not found.")
                elif not user_has_pet_access(db, user, pid):
                    return jsonify({"error": "Cannot book an appointment for another user's pet."}), 403
                else:
                    linked_pet_ids.append(pid)
                    selected_pets.append(
                        {
                            "pet_id": pid,
                            "name": p_row["name"],
                            "species": p_row["species"],
                            "breed": p_row["breed"] or "",
                            "caretaker_label": p_row["caretaker_label"] or "",
                        }
                    )
        except (TypeError, ValueError):
            errors.append("pet_id must be a valid integer.")

    raw_manual_pets = data.get("pets")
    if isinstance(raw_manual_pets, list):
        for idx, mp in enumerate(raw_manual_pets, start=1):
            if not isinstance(mp, dict):
                continue
            m_name = clean_str(mp.get("name"), 100)
            m_species = clean_str(mp.get("species"), 60)
            m_breed = clean_str(mp.get("breed"), 100)
            m_label = clean_str(mp.get("caretaker_label"), 60)
            if not m_name or not m_species:
                errors.append(f"Pet #{idx} requires both name and species.")
                continue
            selected_pets.append(
                {
                    "pet_id": None,
                    "name": m_name,
                    "species": m_species,
                    "breed": m_breed,
                    "caretaker_label": m_label,
                }
            )

    top_pet_name = clean_str(data.get("pet_name"), 100)
    top_pet_species = clean_str(data.get("pet_species"), 60)
    top_pet_breed = clean_str(data.get("pet_breed"), 100)
    if not selected_pets and (top_pet_name or top_pet_species):
        selected_pets.append(
            {
                "pet_id": None,
                "name": top_pet_name,
                "species": top_pet_species,
                "breed": top_pet_breed,
                "caretaker_label": "",
            }
        )

    owner_name = clean_str(data.get("owner_name"), 120) or user["name"]
    owner_email = (clean_str(data.get("owner_email"), 254) or user["email"]).lower()
    owner_phone = clean_str(data.get("owner_phone"), 40) or user.get("phone", "")
    visit_address = clean_str(data.get("visit_address"), 300)
    reason = clean_str(data.get("reason"), 500)
    notes = clean_str(data.get("notes"), 1500)

    if len(owner_name) < 2:
        errors.append("owner_name is required.")
    if not is_valid_email(owner_email):
        errors.append("A valid owner_email is required.")
    if not is_valid_phone(owner_phone):
        errors.append("A valid owner_phone (7 to 15 digits) is required.")
    if not selected_pets:
        errors.append("At least one pet (saved pet or pet name & species) is required.")
    else:
        for p in selected_pets:
            if not p["name"]:
                errors.append("pet_name is required.")
            if not p["species"]:
                errors.append("pet_species is required.")
    if len(reason) < 3:
        errors.append("reason for appointment is required.")
    if service_type == "home_visit" and len(visit_address) < 5:
        errors.append("visit_address is required for home_visit appointments.")

    if errors:
        return jsonify({"error": "Validation failed", "details": errors}), 400

    if not vet["is_available"]:
        return jsonify({"error": "Selected veterinarian is currently unavailable."}), 409
    if service_type == "telemedicine" and not vet["offers_telemedicine"]:
        return jsonify({"error": "Selected veterinarian does not offer telemedicine consultations."}), 400
    if service_type == "home_visit" and not vet["offers_home_visits"]:
        return jsonify({"error": "Selected veterinarian does not offer home visits."}), 400

    scheduled_iso = scheduled_dt.replace(microsecond=0).isoformat()
    conflict = db.execute(
        """
        SELECT id FROM appointments
        WHERE vet_id = ? AND scheduled_at = ? AND status != 'cancelled'
        """,
        (vet["id"], scheduled_iso),
    ).fetchone()
    if conflict:
        return (
            jsonify(
                {
                    "error": "This veterinarian already has an appointment booked at that time. Please pick another slot."
                }
            ),
            409,
        )

    pet_id = linked_pet_ids[0] if linked_pet_ids else None
    pets_count = len(selected_pets)
    pet_name = ", ".join(p["name"] for p in selected_pets)
    pet_species = ", ".join(dict.fromkeys(p["species"] for p in selected_pets))
    pet_breed = ", ".join(p["breed"] for p in selected_pets if p["breed"])

    summary_parts = []
    for p in selected_pets:
        detail = f"{p['species']} - {p['breed']}" if p["breed"] else p["species"]
        prefix = f"[{p['caretaker_label']}] " if p.get("caretaker_label") else ""
        summary_parts.append(f"{prefix}{p['name']} ({detail})")
    pets_summary = "; ".join(summary_parts)

    booking_fee = round(float(current_app.config.get("BOOKING_FEE_AMOUNT", 15.0)), 2)
    consultation_fee = round(float(vet["consultation_fee"]) * pets_count, 2)
    total_amount = round(booking_fee + consultation_fee, 2)

    ref_code = _generate_ref_code()
    meeting_url = (
        f"https://telemed.tether.vet/room/{ref_code.lower()}"
        if service_type == "telemedicine"
        else ""
    )
    now = utc_now_iso()

    cursor = db.execute(
        """
        INSERT INTO appointments (
            reference_code, user_id, pet_id, pet_ids_json, pets_count, pets_summary, vet_id,
            owner_name, owner_email, owner_phone,
            pet_name, pet_species, pet_breed, service_type, scheduled_at,
            status, visit_address, meeting_url, reason, notes,
            booking_fee, consultation_fee, total_amount, amount_paid, balance_due,
            payment_status, payment_method, workflow_stage,
            created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, 0.0, ?, 'unpaid', ?, 'requested', ?, ?)
        """,
        (
            ref_code,
            user["id"],
            pet_id,
            json.dumps(linked_pet_ids),
            pets_count,
            pets_summary,
            vet["id"],
            owner_name,
            owner_email,
            owner_phone,
            pet_name,
            pet_species,
            pet_breed,
            service_type,
            scheduled_iso,
            visit_address,
            meeting_url,
            reason,
            notes,
            booking_fee,
            consultation_fee,
            total_amount,
            total_amount,
            payment_method,
            now,
            now,
        ),
    )
    appointment_id = int(cursor.lastrowid)
    db.commit()

    appt = _fetch_appointment_detail(db, appointment_id)
    return (
        jsonify(
            {
                "message": "Booking request submitted! Next: Clinic Manager will assign your doctor, then Finance will send your payment link.",
                "appointment": appt,
            }
        ),
        201,
    )


@appointments_bp.post("/<int:appointment_id>/assign-doctor")
@login_required(roles=CLINIC_MANAGER_ROLES)
def assign_doctor(appointment_id: int):
    """Step 2 (Clinic Manager / Admin): Assign or confirm the attending veterinarian for a booking."""
    user = get_current_user()
    db = get_db()
    existing = _fetch_appointment_detail(db, appointment_id)
    if not existing:
        return jsonify({"error": "Appointment not found."}), 404
    if existing["status"] == "cancelled":
        return jsonify({"error": "Cannot assign a doctor to a cancelled appointment."}), 400

    data = get_payload()
    try:
        vet_id = int(data.get("vet_id") or existing["vet_id"])
    except (TypeError, ValueError):
        return jsonify({"error": "A valid integer vet_id is required."}), 400

    vet = db.execute("SELECT * FROM vets WHERE id = ?", (vet_id,)).fetchone()
    if not vet:
        return jsonify({"error": "Selected veterinarian not found."}), 404
    if not vet["is_available"]:
        return jsonify({"error": "Selected veterinarian is currently unavailable."}), 409
    if existing["service_type"] == "telemedicine" and not vet["offers_telemedicine"]:
        return jsonify({"error": "Selected veterinarian does not offer telemedicine."}), 400
    if existing["service_type"] == "home_visit" and not vet["offers_home_visits"]:
        return jsonify({"error": "Selected veterinarian does not offer home visits."}), 400

    conflict = db.execute(
        """
        SELECT id FROM appointments
        WHERE vet_id = ? AND scheduled_at = ? AND status != 'cancelled' AND id != ?
        """,
        (vet_id, existing["scheduled_at"], appointment_id),
    ).fetchone()
    if conflict:
        return jsonify({"error": "That veterinarian already has an appointment at this date and time."}), 409

    assignment_notes = clean_str(data.get("assignment_notes"), 500)
    pets_count = int(existing.get("pets_count") or 1)
    booking_fee = round(float(existing["booking_fee"]), 2)
    consultation_fee = round(float(vet["consultation_fee"]) * pets_count, 2)
    total_amount = round(booking_fee + consultation_fee, 2)
    amount_paid = round(float(existing["amount_paid"]), 2)
    balance_due = round(max(0.0, total_amount - amount_paid), 2)

    # Advance stage to doctor_assigned if still at requested
    next_stage = (
        "doctor_assigned"
        if existing["workflow_stage"] == "requested"
        else existing["workflow_stage"]
    )
    now = utc_now_iso()

    db.execute(
        """
        UPDATE appointments
        SET vet_id = ?,
            consultation_fee = ?,
            total_amount = ?,
            balance_due = ?,
            assigned_by_user_id = ?,
            doctor_assigned_at = ?,
            assignment_notes = ?,
            workflow_stage = ?,
            updated_at = ?
        WHERE id = ?
        """,
        (
            vet_id,
            consultation_fee,
            total_amount,
            balance_due,
            user["id"],
            now,
            assignment_notes,
            next_stage,
            now,
            appointment_id,
        ),
    )
    db.commit()

    updated = _fetch_appointment_detail(db, appointment_id)
    return (
        jsonify(
            {
                "message": f"Assigned {vet['name']} to booking {updated['reference_code']}. Ready for Finance Manager to send payment link.",
                "appointment": updated,
            }
        ),
        200,
    )


@appointments_bp.post("/<int:appointment_id>/send-payment-link")
@login_required(roles=FINANCE_ROLES)
def send_payment_link(appointment_id: int):
    """Step 3 / Step 5 (Finance Manager / Admin): Confirm & send booking or full payment link to customer."""
    user = get_current_user()
    db = get_db()
    existing = _fetch_appointment_detail(db, appointment_id)
    if not existing:
        return jsonify({"error": "Appointment not found."}), 404
    if existing["status"] == "cancelled":
        return jsonify({"error": "Cannot send a payment link for a cancelled appointment."}), 400

    data = get_payload()
    link_type = clean_str(data.get("link_type"), 20).lower() or "booking"
    finance_notes = clean_str(data.get("finance_notes"), 500)
    if link_type not in {"booking", "full"}:
        return jsonify({"error": "link_type must be 'booking' or 'full'."}), 400

    now = utc_now_iso()

    if link_type == "booking":
        if existing["workflow_stage"] == "requested":
            return (
                jsonify(
                    {
                        "error": "A veterinarian must be assigned by the Clinic Manager before sending the booking fee payment link."
                    }
                ),
                400,
            )
        if existing["payment_status"] in ("booking_paid", "fully_paid"):
            return jsonify({"error": "Booking fee has already been paid for this appointment."}), 409

        token = existing.get("booking_payment_token") or _generate_payment_token("BK")
        pay_url = f"/appointments.html?pay_token={token}&type=booking&id={appointment_id}"
        db.execute(
            """
            UPDATE appointments
            SET booking_payment_token = ?,
                booking_payment_url = ?,
                booking_link_sent_at = ?,
                finance_approved_by = ?,
                finance_notes = ?,
                workflow_stage = 'booking_link_sent',
                updated_at = ?
            WHERE id = ?
            """,
            (token, pay_url, now, user["id"], finance_notes or existing.get("finance_notes", ""), now, appointment_id),
        )
        db.commit()
        updated = _fetch_appointment_detail(db, appointment_id)
        return (
            jsonify(
                {
                    "message": f"Booking fee payment link sent to {updated['owner_name']} ({updated['owner_email']}). Customer can now see and pay.",
                    "payment_link": pay_url,
                    "appointment": updated,
                }
            ),
            200,
        )

    # link_type == "full"
    if existing["payment_status"] == "fully_paid":
        return jsonify({"error": "This appointment is already paid in full."}), 409
    if existing["payment_status"] != "booking_paid":
        return (
            jsonify(
                {
                    "error": "Booking fee must be paid before sending the full consultation balance payment link."
                }
            ),
            400,
        )

    token = existing.get("full_payment_token") or _generate_payment_token("FL")
    pay_url = f"/appointments.html?pay_token={token}&type=full&id={appointment_id}"
    db.execute(
        """
        UPDATE appointments
        SET full_payment_token = ?,
            full_payment_url = ?,
            full_link_sent_at = ?,
            finance_approved_by = ?,
            finance_notes = ?,
            workflow_stage = 'full_link_sent',
            updated_at = ?
        WHERE id = ?
        """,
        (token, pay_url, now, user["id"], finance_notes or existing.get("finance_notes", ""), now, appointment_id),
    )
    db.commit()
    updated = _fetch_appointment_detail(db, appointment_id)
    return (
        jsonify(
            {
                "message": f"Full balance payment link sent to {updated['owner_name']} ({updated['owner_email']}). Customer can now see and pay the remaining balance.",
                "payment_link": pay_url,
                "appointment": updated,
            }
        ),
        200,
    )


@appointments_bp.post("/<int:appointment_id>/pay-booking")
@login_required()
def pay_booking_fee(appointment_id: int):
    """Step 4: Pay the booking fee (ONLY allowed for customers AFTER Finance sends the booking link)."""
    user = get_current_user()
    db = get_db()
    existing = _fetch_appointment_detail(db, appointment_id)
    if not existing:
        return jsonify({"error": "Appointment not found."}), 404
    if not _can_access_appointment(db, user, existing):
        return jsonify({"error": "Forbidden."}), 403
    if existing["status"] == "cancelled":
        return jsonify({"error": "Cannot pay for a cancelled appointment."}), 400
    if existing["payment_status"] in ("booking_paid", "fully_paid"):
        return jsonify({"error": "Booking fee has already been paid."}), 409

    is_finance_actor = user["role"] in FINANCE_ROLES
    if not is_finance_actor and not existing["progress"]["booking_link_ready"]:
        return (
            jsonify(
                {
                    "error": "Payment link has not been sent by the Finance Manager yet. Please wait for Finance to confirm and send your booking payment link."
                }
            ),
            403,
        )

    data = get_payload()
    payment_method = clean_str(data.get("payment_method"), 30).lower() or existing["payment_method"] or "card"
    if payment_method not in VALID_PAYMENT_METHODS:
        return (
            jsonify(
                {"error": f"payment_method must be one of: {', '.join(sorted(VALID_PAYMENT_METHODS))}."}
            ),
            400,
        )

    booking_fee = round(float(existing["booking_fee"]), 2)
    consultation_fee = round(float(existing["consultation_fee"]), 2)
    booking_receipt_number = _generate_receipt_number("BK")
    now = utc_now_iso()

    db.execute(
        """
        UPDATE appointments
        SET amount_paid = ?,
            balance_due = ?,
            payment_status = 'booking_paid',
            payment_method = ?,
            booking_receipt_number = ?,
            booking_paid_at = ?,
            booking_link_sent_at = CASE WHEN booking_link_sent_at = '' THEN ? ELSE booking_link_sent_at END,
            status = 'confirmed',
            workflow_stage = 'booking_paid',
            updated_at = ?
        WHERE id = ?
        """,
        (booking_fee, consultation_fee, payment_method, booking_receipt_number, now, now, now, appointment_id),
    )

    db.execute(
        """
        INSERT INTO payments (
            receipt_number, appointment_id, user_id, payment_type,
            amount, payment_method, status, notes, created_at
        )
        VALUES (?, ?, ?, 'booking_fee', ?, ?, 'paid', ?, ?)
        """,
        (
            booking_receipt_number,
            appointment_id,
            user["id"],
            booking_fee,
            payment_method,
            f"Booking reservation fee for {existing['reference_code']}",
            now,
        ),
    )
    db.commit()

    updated = _fetch_appointment_detail(db, appointment_id)
    return (
        jsonify(
            {
                "message": "Booking fee paid & appointment confirmed! Your Booking Fee Receipt is ready to download.",
                "appointment": updated,
                "receipts": {
                    "booking_receipt_url": f"/api/appointments/{appointment_id}/receipt/booking",
                    "full_receipt_url": None,
                },
            }
        ),
        200,
    )


@appointments_bp.post("/<int:appointment_id>/pay-full")
@login_required()
def pay_full_balance(appointment_id: int):
    """Step 6: Pay the remaining consultation balance (ONLY allowed for customers AFTER Finance sends the full link)."""
    user = get_current_user()
    db = get_db()
    existing = _fetch_appointment_detail(db, appointment_id)
    if not existing:
        return jsonify({"error": "Appointment not found."}), 404
    if not _can_access_appointment(db, user, existing):
        return jsonify({"error": "Forbidden."}), 403
    if existing["status"] == "cancelled":
        return jsonify({"error": "Cannot pay balance for a cancelled appointment."}), 400
    if existing["payment_status"] == "fully_paid":
        return jsonify({"error": "This appointment is already paid in full."}), 409
    if existing["payment_status"] != "booking_paid":
        return jsonify({"error": "Booking fee must be paid first before paying the full consultation balance."}), 400

    is_finance_actor = user["role"] in FINANCE_ROLES
    if not is_finance_actor and not existing["progress"]["full_link_ready"]:
        return (
            jsonify(
                {
                    "error": "Full payment link has not been sent by the Finance Manager yet. Please wait for Finance to send your full balance payment link."
                }
            ),
            403,
        )

    data = get_payload()
    payment_method = clean_str(data.get("payment_method"), 30).lower() or existing["payment_method"] or "card"
    if payment_method not in VALID_PAYMENT_METHODS:
        return (
            jsonify(
                {"error": f"payment_method must be one of: {', '.join(sorted(VALID_PAYMENT_METHODS))}."}
            ),
            400,
        )

    remaining = round(float(existing["balance_due"]), 2)
    full_receipt_number = _generate_receipt_number("FL")
    now = utc_now_iso()
    next_status = "confirmed" if existing["status"] == "pending" else existing["status"]

    db.execute(
        """
        UPDATE appointments
        SET amount_paid = total_amount,
            balance_due = 0.0,
            payment_status = 'fully_paid',
            payment_method = ?,
            full_receipt_number = ?,
            full_paid_at = ?,
            full_link_sent_at = CASE WHEN full_link_sent_at = '' THEN ? ELSE full_link_sent_at END,
            status = ?,
            workflow_stage = 'fully_paid',
            updated_at = ?
        WHERE id = ?
        """,
        (payment_method, full_receipt_number, now, now, next_status, now, appointment_id),
    )

    db.execute(
        """
        INSERT INTO payments (
            receipt_number, appointment_id, user_id, payment_type,
            amount, payment_method, status, notes, created_at
        )
        VALUES (?, ?, ?, 'full_payment', ?, ?, 'paid', ?, ?)
        """,
        (
            full_receipt_number,
            appointment_id,
            user["id"],
            remaining,
            payment_method,
            f"Full consultation balance payment for {existing['reference_code']}",
            now,
        ),
    )
    db.commit()

    updated = _fetch_appointment_detail(db, appointment_id)
    return (
        jsonify(
            {
                "message": "Full payment completed! Your Full Payment Receipt is ready to download.",
                "appointment": updated,
                "receipts": {
                    "booking_receipt_url": f"/api/appointments/{appointment_id}/receipt/booking",
                    "full_receipt_url": f"/api/appointments/{appointment_id}/receipt/full",
                },
            }
        ),
        200,
    )


@appointments_bp.get("/<int:appointment_id>/receipt/<receipt_type>")
@login_required()
def download_receipt(appointment_id: int, receipt_type: str):
    """Download either the separate 'booking' fee receipt or the 'full' payment receipt."""
    rtype = receipt_type.strip().lower()
    if rtype not in {"booking", "full"}:
        return jsonify({"error": "Receipt type must be 'booking' or 'full'."}), 400

    user = get_current_user()
    db = get_db()
    appt = _fetch_appointment_detail(db, appointment_id)
    if not appt:
        return jsonify({"error": "Appointment not found."}), 404
    if not _can_access_appointment(db, user, appt):
        return jsonify({"error": "Forbidden."}), 403

    if rtype == "booking" and not appt.get("booking_receipt_number"):
        return jsonify({"error": "Booking fee receipt is available only after the booking fee is paid."}), 400
    if rtype == "full" and (appt.get("payment_status") != "fully_paid" or not appt.get("full_receipt_number")):
        return (
            jsonify(
                {
                    "error": "Full payment receipt is only available after the full consultation balance is paid."
                }
            ),
            400,
        )

    receipt = build_receipt_payload(appt, rtype)
    fmt = clean_str(request.args.get("format"), 10).lower() or "html"
    slug_label = "Full-Payment" if rtype == "full" else "Booking-Fee"

    if fmt == "json":
        return jsonify({"receipt": receipt}), 200
    if fmt == "txt":
        filename = f"Tether-{slug_label}-Receipt-{appt['reference_code']}.txt"
        return Response(
            render_receipt_text(receipt),
            mimetype="text/plain; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    filename = f"Tether-{slug_label}-Receipt-{appt['reference_code']}.html"
    return Response(
        render_receipt_html(receipt),
        mimetype="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@appointments_bp.get("")
@login_required()
def list_appointments():
    """List appointments with live progress (scoped to user + shared pets, or all for clinic/finance/admin)."""
    user = get_current_user()
    db = get_db()

    clauses: list[str] = []
    params: list = []

    if user["role"] == "pet_owner":
        accessible_pet_ids = get_accessible_pet_ids(db, user["id"])
        if accessible_pet_ids:
            ph = ",".join("?" for _ in accessible_pet_ids)
            clauses.append(f"(a.user_id = ? OR LOWER(a.owner_email) = ? OR a.pet_id IN ({ph}))")
            params.extend([user["id"], user["email"].lower(), *accessible_pet_ids])
        else:
            clauses.append("(a.user_id = ? OR LOWER(a.owner_email) = ?)")
            params.extend([user["id"], user["email"].lower()])
    elif user["role"] == "vet":
        clauses.append("(v.user_id = ? OR a.user_id = ?)")
        params.extend([user["id"], user["id"]])
    elif user["role"] == "medical_supplier":
        clauses.append("a.user_id = ?")
        params.append(user["id"])

    ref = clean_str(request.args.get("reference_code"), 40).upper()
    if ref:
        clauses.append("a.reference_code = ?")
        params.append(ref)

    stage = clean_str(request.args.get("workflow_stage"), 30).lower()
    if stage:
        clauses.append("a.workflow_stage = ?")
        params.append(stage)

    status = clean_str(request.args.get("status"), 20).lower()
    if status:
        clauses.append("a.status = ?")
        params.append(status)

    payment_status = clean_str(request.args.get("payment_status"), 20).lower()
    if payment_status:
        clauses.append("a.payment_status = ?")
        params.append(payment_status)

    service_type = clean_str(request.args.get("service_type"), 30).lower()
    if service_type:
        clauses.append("a.service_type = ?")
        params.append(service_type)

    vet_id = request.args.get("vet_id")
    if vet_id:
        try:
            clauses.append("a.vet_id = ?")
            params.append(int(vet_id))
        except ValueError:
            return jsonify({"error": "vet_id must be an integer."}), 400

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = db.execute(
        f"""
        SELECT a.*, v.name AS vet_name, v.clinic_name, v.consultation_fee AS vet_consultation_fee,
               cm.name AS assigned_by_name, fm.name AS finance_approved_by_name
        FROM appointments a
        JOIN vets v ON v.id = a.vet_id
        LEFT JOIN users cm ON cm.id = a.assigned_by_user_id
        LEFT JOIN users fm ON fm.id = a.finance_approved_by
        {where_sql}
        ORDER BY a.created_at DESC, a.scheduled_at ASC
        """,
        params,
    ).fetchall()
    return jsonify({"count": len(rows), "appointments": [_enrich_appointment(r) for r in rows]}), 200


@appointments_bp.get("/<appointment_key>")
@login_required()
def get_appointment(appointment_key: str):
    """Fetch a single appointment with live progress by numeric ID or reference_code."""
    user = get_current_user()
    db = get_db()
    if appointment_key.isdigit():
        row = _fetch_appointment_detail(db, int(appointment_key))
    else:
        found = db.execute(
            "SELECT id FROM appointments WHERE reference_code = ?",
            (appointment_key.upper(),),
        ).fetchone()
        row = _fetch_appointment_detail(db, found["id"]) if found else None

    if not row:
        return jsonify({"error": "Appointment not found."}), 404
    if not _can_access_appointment(db, user, row):
        return jsonify({"error": "Forbidden."}), 403
    return jsonify({"appointment": row}), 200


@appointments_bp.patch("/<int:appointment_id>")
@login_required()
def update_appointment(appointment_id: int):
    """Update appointment status, reschedule time, or edit notes."""
    user = get_current_user()
    db = get_db()
    existing = _fetch_appointment_detail(db, appointment_id)
    if not existing:
        return jsonify({"error": "Appointment not found."}), 404
    if not _can_access_appointment(db, user, existing):
        return jsonify({"error": "Forbidden."}), 403

    data = get_payload()
    errors: list[str] = []

    new_status = clean_str(data.get("status"), 20).lower() if "status" in data else existing["status"]
    if new_status not in VALID_STATUSES:
        errors.append(f"status must be one of: {', '.join(sorted(VALID_STATUSES))}.")

    new_scheduled = existing["scheduled_at"]
    if "scheduled_at" in data:
        parsed = parse_iso_datetime(clean_str(data.get("scheduled_at"), 64))
        if not parsed:
            errors.append("scheduled_at must be a valid ISO-8601 date/time.")
        else:
            new_scheduled = parsed.replace(microsecond=0).isoformat()

    new_notes = clean_str(data.get("notes"), 1500) if "notes" in data else existing["notes"]
    new_address = (
        clean_str(data.get("visit_address"), 300)
        if "visit_address" in data
        else existing["visit_address"]
    )
    if existing["service_type"] == "home_visit" and len(new_address) < 5:
        errors.append("visit_address cannot be empty for a home_visit appointment.")

    if errors:
        return jsonify({"error": "Validation failed", "details": errors}), 400

    if new_scheduled != existing["scheduled_at"] and new_status != "cancelled":
        conflict = db.execute(
            """
            SELECT id FROM appointments
            WHERE vet_id = ? AND scheduled_at = ? AND status != 'cancelled' AND id != ?
            """,
            (existing["vet_id"], new_scheduled, appointment_id),
        ).fetchone()
        if conflict:
            return jsonify({"error": "Selected time slot is already booked for this veterinarian."}), 409

    next_stage = "cancelled" if new_status == "cancelled" else existing["workflow_stage"]
    now = utc_now_iso()
    db.execute(
        """
        UPDATE appointments
        SET status = ?, workflow_stage = ?, scheduled_at = ?, notes = ?, visit_address = ?, updated_at = ?
        WHERE id = ?
        """,
        (new_status, next_stage, new_scheduled, new_notes, new_address, now, appointment_id),
    )
    db.commit()

    updated = _fetch_appointment_detail(db, appointment_id)
    return jsonify({"message": "Appointment updated.", "appointment": updated}), 200


@appointments_bp.delete("/<int:appointment_id>")
@login_required()
def cancel_appointment(appointment_id: int):
    """Cancel an appointment."""
    user = get_current_user()
    db = get_db()
    existing = _fetch_appointment_detail(db, appointment_id)
    if not existing:
        return jsonify({"error": "Appointment not found."}), 404
    if not _can_access_appointment(db, user, existing):
        return jsonify({"error": "Forbidden."}), 403

    db.execute(
        "UPDATE appointments SET status = 'cancelled', workflow_stage = 'cancelled', updated_at = ? WHERE id = ?",
        (utc_now_iso(), appointment_id),
    )
    db.commit()
    return jsonify({"message": "Appointment cancelled.", "appointment_id": appointment_id}), 200
