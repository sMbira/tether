"""Customer Pet Medical Records Book endpoints (/api/records)."""

from __future__ import annotations

import html
import secrets
from datetime import date, datetime, timezone

from flask import Blueprint, Response, jsonify, request

from backend.auth_utils import get_current_user, login_required
from backend.database import (
    get_accessible_pet_ids,
    get_db,
    row_to_dict,
    user_has_pet_access,
    utc_now_iso,
)
from backend.validators import clean_str, get_payload, parse_bool_query, parse_iso_datetime

records_bp = Blueprint("records", __name__, url_prefix="/api/records")

CLINICAL_ROLES = ("admin", "clinic_manager", "staff", "vet")


def _generate_record_code() -> str:
    return f"MED-{secrets.token_hex(3).upper()}"


def compute_vaccine_status(next_vaccine_date: str | None) -> str:
    """Classify a next_vaccine_date as overdue, due_soon (<= 30 days), upcoming, or none."""
    raw = (next_vaccine_date or "").strip()
    if not raw:
        return "none"
    try:
        target = date.fromisoformat(raw[:10])
    except ValueError:
        return "none"

    today = datetime.now(timezone.utc).date()
    delta = (target - today).days
    if delta < 0:
        return "overdue"
    if delta <= 30:
        return "due_soon"
    return "upcoming"


def _enrich_record(row) -> dict:
    d = dict(row)
    d["vaccine_status"] = compute_vaccine_status(d.get("next_vaccine_date"))
    return d


def _render_records_book_html(owner_name: str, owner_email: str, records: list[dict]) -> str:
    esc = html.escape
    cards = []
    for r in records:
        vax_badge = {
            "overdue": "<span class='badge red'>OVERDUE</span>",
            "due_soon": "<span class='badge amber'>DUE SOON</span>",
            "upcoming": "<span class='badge green'>UPCOMING</span>",
        }.get(r["vaccine_status"], "")
        cards.append(
            f"""
            <div class="entry">
              <div class="entry-head">
                <div>
                  <h3>{esc(r['pet_name'])} ({esc(r['pet_species'])}) &mdash; Age at Visit: {esc(r['pet_age_at_visit'])}</h3>
                  <small>Record #{esc(r['record_code'])} &bull; Visit Date &amp; Time: {esc(r['visit_datetime'])}</small>
                </div>
                <div class="doctor">Attending Doctor: <strong>{esc(r['doctor_name'])}</strong><br><small>{esc(r.get('clinic_name') or '')}</small></div>
              </div>
              <p><strong>Ailment Treated:</strong> {esc(r['ailment'])}</p>
              <p><strong>Medical Intervention Done:</strong> {esc(r['intervention'])}</p>
              <p><strong>Vaccines Given:</strong> {esc(r['vaccines_given'] or 'None administered')}</p>
              <p><strong>Next Vaccine Schedule:</strong> {esc(r['next_vaccine_date'] or 'Not scheduled')} {vax_badge}
                 {(' &mdash; ' + esc(r['next_vaccine_notes'])) if r.get('next_vaccine_notes') else ''}</p>
            </div>
            """
        )

    body_html = "".join(cards) if cards else "<p>No medical records recorded yet.</p>"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Tether Pet Medical Records Book - {esc(owner_name)}</title>
<style>
  body {{ font-family: Arial, Helvetica, sans-serif; background: #f3f7f4; color: #1f2937; margin: 0; padding: 24px 16px; }}
  .book {{ max-width: 820px; margin: 0 auto; background: #fff; border-radius: 12px; box-shadow: 0 8px 24px rgba(0,0,0,0.08); overflow: hidden; border: 1px solid #e5e7eb; }}
  .cover {{ background: #0f5c52; color: #fff; padding: 24px 28px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; }}
  .cover h1 {{ margin: 0; font-size: 1.5em; }}
  .cover p {{ margin: 4px 0 0; opacity: 0.92; font-size: 0.92em; }}
  .content {{ padding: 24px 28px; }}
  .entry {{ border: 1px solid #cde2dc; border-left: 5px solid #0f5c52; border-radius: 8px; padding: 16px; margin-bottom: 16px; background: #fbfefd; }}
  .entry-head {{ display: flex; justify-content: space-between; flex-wrap: wrap; gap: 10px; border-bottom: 1px solid #e5e7eb; padding-bottom: 10px; margin-bottom: 10px; }}
  .entry h3 {{ margin: 0 0 4px; color: #0f5c52; font-size: 1.1em; }}
  .doctor {{ text-align: right; font-size: 0.9em; color: #374151; }}
  .entry p {{ margin: 6px 0; line-height: 1.5; font-size: 0.94em; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.78em; font-weight: bold; margin-left: 6px; }}
  .badge.green {{ background: #dcfce7; color: #14532d; }}
  .badge.amber {{ background: #fef3c7; color: #92400e; }}
  .badge.red {{ background: #fee2e2; color: #991b1b; }}
  .footer {{ text-align: center; padding: 16px 24px 24px; color: #6b7280; font-size: 0.86em; }}
  .print-btn {{ background: #2e8b57; color: #fff; border: none; padding: 10px 18px; border-radius: 6px; font-weight: bold; cursor: pointer; }}
  @media print {{ body {{ background: #fff; padding: 0; }} .book {{ box-shadow: none; border: none; }} .print-btn {{ display: none; }} }}
</style>
</head>
<body>
  <div class="book">
    <div class="cover">
      <div>
        <h1>Tether Pet Medical Records Book</h1>
        <p>Registered Customer: {esc(owner_name)} ({esc(owner_email)})</p>
      </div>
      <button class="print-btn" onclick="window.print()">Print / Save as PDF</button>
    </div>
    <div class="content">{body_html}</div>
    <div class="footer">Tether Veterinary Care &bull; Official Customer Pet Health Records Book &bull; Tether@gmail.com</div>
  </div>
</body>
</html>
"""


def _build_customer_records_scope(db, user_id: int) -> tuple[str, list]:
    """Return SQL clause & params matching a customer's own AND shared family pets' records."""
    accessible_pet_ids = get_accessible_pet_ids(db, user_id)
    sub_clauses = ["r.owner_id = ?"]
    params: list = [user_id]

    if accessible_pet_ids:
        placeholders = ",".join("?" for _ in accessible_pet_ids)
        sub_clauses.append(f"r.pet_id IN ({placeholders})")
        params.extend(accessible_pet_ids)

        # Also match records logged without pet_id when owner_id is a primary/co-owner of a shared pet with the same name
        shared_pets = db.execute(
            f"""
            SELECT DISTINCT p.id, p.owner_id, p.name
            FROM pets p
            LEFT JOIN pet_co_owners c ON c.pet_id = p.id
            WHERE p.id IN ({placeholders})
              AND (c.user_id IS NOT NULL)
            """,
            accessible_pet_ids,
        ).fetchall()
        for sp in shared_pets:
            family_user_rows = db.execute(
                """
                SELECT owner_id AS uid FROM pets WHERE id = ?
                UNION
                SELECT user_id AS uid FROM pet_co_owners WHERE pet_id = ?
                """,
                (sp["id"], sp["id"]),
            ).fetchall()
            f_uids = [int(r["uid"]) for r in family_user_rows]
            if f_uids:
                u_ph = ",".join("?" for _ in f_uids)
                sub_clauses.append(f"(r.owner_id IN ({u_ph}) AND LOWER(r.pet_name) = LOWER(?))")
                params.extend(f_uids)
                params.append(sp["name"])

    return f"({' OR '.join(sub_clauses)})", params


@records_bp.get("")
@login_required()
def list_records():
    """List pet medical records (includes shared family pets for customers, or all for admin/staff/vet)."""
    user = get_current_user()
    db = get_db()

    clauses: list[str] = []
    params: list = []

    if user["role"] not in CLINICAL_ROLES:
        scope_sql, scope_params = _build_customer_records_scope(db, user["id"])
        clauses.append(scope_sql)
        params.extend(scope_params)
    else:
        owner_id = request.args.get("owner_id")
        if owner_id:
            try:
                clauses.append("r.owner_id = ?")
                params.append(int(owner_id))
            except ValueError:
                return jsonify({"error": "owner_id must be an integer."}), 400

    pet_id = request.args.get("pet_id")
    if pet_id:
        try:
            clauses.append("r.pet_id = ?")
            params.append(int(pet_id))
        except ValueError:
            return jsonify({"error": "pet_id must be an integer."}), 400

    pet_name = clean_str(request.args.get("pet_name"), 100)
    if pet_name:
        clauses.append("LOWER(r.pet_name) = LOWER(?)")
        params.append(pet_name)

    q = clean_str(request.args.get("q"), 120)
    if q:
        like = f"%{q}%"
        clauses.append(
            "(r.pet_name LIKE ? OR r.ailment LIKE ? OR r.intervention LIKE ? OR r.vaccines_given LIKE ? OR r.doctor_name LIKE ? OR u.name LIKE ?)"
        )
        params.extend([like, like, like, like, like, like])

    upcoming_only = parse_bool_query(request.args.get("upcoming_vaccines"))
    if upcoming_only:
        clauses.append("r.next_vaccine_date != ''")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = db.execute(
        f"""
        SELECT r.*, u.name AS owner_name, u.email AS owner_email
        FROM medical_records r
        JOIN users u ON u.id = r.owner_id
        {where_sql}
        ORDER BY r.visit_datetime DESC, r.id DESC
        """,
        params,
    ).fetchall()

    records = [_enrich_record(row) for row in rows]
    return jsonify({"count": len(records), "records": records}), 200


@records_bp.get("/book/download")
@login_required()
def download_records_book():
    """Download the signed-in customer's Pet Medical Records Book as printable HTML."""
    user = get_current_user()
    db = get_db()

    target_owner_id = user["id"]
    if user["role"] in CLINICAL_ROLES and request.args.get("owner_id"):
        try:
            target_owner_id = int(request.args.get("owner_id"))
        except ValueError:
            return jsonify({"error": "owner_id must be an integer."}), 400

    owner = db.execute(
        "SELECT id, name, email FROM users WHERE id = ?", (target_owner_id,)
    ).fetchone()
    if not owner:
        return jsonify({"error": "Customer not found."}), 404

    scope_sql, scope_params = _build_customer_records_scope(db, target_owner_id)
    clauses = [scope_sql]
    params: list = list(scope_params)

    pet_name = clean_str(request.args.get("pet_name"), 100)
    if pet_name:
        clauses.append("LOWER(r.pet_name) = LOWER(?)")
        params.append(pet_name)

    rows = db.execute(
        f"""
        SELECT r.*, u.name AS owner_name, u.email AS owner_email
        FROM medical_records r
        JOIN users u ON u.id = r.owner_id
        WHERE {' AND '.join(clauses)}
        ORDER BY r.visit_datetime DESC, r.id DESC
        """,
        params,
    ).fetchall()
    records = [_enrich_record(row) for row in rows]

    html_doc = _render_records_book_html(owner["name"], owner["email"], records)
    safe_suffix = f"-{pet_name.replace(' ', '_')}" if pet_name else ""
    filename = f"Tether-Medical-Records-Book{safe_suffix}.html"
    return Response(
        html_doc,
        mimetype="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@records_bp.get("/<record_key>")
@login_required()
def get_record(record_key: str):
    """Fetch a single medical record by numeric ID or MED-XXXXXX record code."""
    user = get_current_user()
    db = get_db()

    if record_key.isdigit():
        row = db.execute(
            """
            SELECT r.*, u.name AS owner_name, u.email AS owner_email
            FROM medical_records r
            JOIN users u ON u.id = r.owner_id
            WHERE r.id = ?
            """,
            (int(record_key),),
        ).fetchone()
    else:
        row = db.execute(
            """
            SELECT r.*, u.name AS owner_name, u.email AS owner_email
            FROM medical_records r
            JOIN users u ON u.id = r.owner_id
            WHERE r.record_code = ?
            """,
            (record_key.upper(),),
        ).fetchone()

    if not row:
        return jsonify({"error": "Medical record not found."}), 404
    has_shared_access = row["pet_id"] is not None and user_has_pet_access(db, user, int(row["pet_id"]))
    if row["owner_id"] != user["id"] and not has_shared_access and user["role"] not in CLINICAL_ROLES:
        return jsonify({"error": "Forbidden."}), 403

    return jsonify({"record": _enrich_record(row)}), 200


@records_bp.post("")
@login_required(roles=CLINICAL_ROLES)
def create_record():
    """Add a clinical intervention record to a registered customer's Records Book."""
    actor = get_current_user()
    data = get_payload()
    db = get_db()

    errors: list[str] = []

    try:
        owner_id = int(data.get("owner_id"))
    except (TypeError, ValueError):
        owner_id = 0
        errors.append("A valid registered customer owner_id is required.")

    owner = db.execute("SELECT id, name, email FROM users WHERE id = ?", (owner_id,)).fetchone() if owner_id else None
    if owner_id and not owner:
        return jsonify({"error": "Registered customer (owner_id) not found."}), 404

    pet_id = None
    pet_row = None
    if data.get("pet_id") is not None and data.get("pet_id") != "":
        try:
            pet_id = int(data.get("pet_id"))
            pet_row = db.execute("SELECT * FROM pets WHERE id = ?", (pet_id,)).fetchone()
            if not pet_row:
                errors.append("Selected pet_id not found.")
        except (TypeError, ValueError):
            errors.append("pet_id must be an integer.")

    vet_id = None
    vet_row = None
    if data.get("vet_id") is not None and data.get("vet_id") != "":
        try:
            vet_id = int(data.get("vet_id"))
            vet_row = db.execute("SELECT * FROM vets WHERE id = ?", (vet_id,)).fetchone()
            if not vet_row:
                errors.append("Selected vet_id not found.")
        except (TypeError, ValueError):
            errors.append("vet_id must be an integer.")

    appointment_id = None
    if data.get("appointment_id") is not None and data.get("appointment_id") != "":
        try:
            appointment_id = int(data.get("appointment_id"))
        except (TypeError, ValueError):
            errors.append("appointment_id must be an integer.")

    pet_name = clean_str(data.get("pet_name"), 100) or (pet_row["name"] if pet_row else "")
    pet_species = clean_str(data.get("pet_species"), 60) or (pet_row["species"] if pet_row else "")
    pet_breed = clean_str(data.get("pet_breed"), 100) or (pet_row["breed"] if pet_row else "")
    default_age = (
        f"{pet_row['age_years']} years"
        if pet_row and pet_row["age_years"] is not None
        else ""
    )
    pet_age_at_visit = clean_str(data.get("pet_age_at_visit"), 60) or default_age
    ailment = clean_str(data.get("ailment"), 300)
    intervention = clean_str(data.get("intervention"), 2500)
    vaccines_given = clean_str(data.get("vaccines_given"), 500)
    next_vaccine_date = clean_str(data.get("next_vaccine_date"), 30)
    next_vaccine_notes = clean_str(data.get("next_vaccine_notes"), 300)
    doctor_name = clean_str(data.get("doctor_name"), 120) or (vet_row["name"] if vet_row else "")
    clinic_name = clean_str(data.get("clinic_name"), 160) or (vet_row["clinic_name"] if vet_row else "")

    visit_raw = clean_str(data.get("visit_datetime"), 64)
    visit_dt = parse_iso_datetime(visit_raw) if visit_raw else datetime.now(timezone.utc)
    if visit_raw and not visit_dt:
        errors.append("visit_datetime must be a valid ISO-8601 date/time.")

    if next_vaccine_date:
        try:
            date.fromisoformat(next_vaccine_date[:10])
            next_vaccine_date = next_vaccine_date[:10]
        except ValueError:
            errors.append("next_vaccine_date must be YYYY-MM-DD.")

    if not pet_name:
        errors.append("pet_name is required.")
    if not pet_species:
        errors.append("pet_species is required.")
    if not pet_age_at_visit:
        errors.append("pet_age_at_visit is required (e.g. '3 years' or '8 months').")
    if len(ailment) < 3:
        errors.append("ailment treated is required.")
    if len(intervention) < 5:
        errors.append("medical intervention details are required.")
    if len(doctor_name) < 2:
        errors.append("doctor_name (or vet_id) is required.")

    if errors:
        return jsonify({"error": "Validation failed", "details": errors}), 400

    record_code = _generate_record_code()
    visit_iso = visit_dt.replace(microsecond=0).isoformat()
    now = utc_now_iso()

    cursor = db.execute(
        """
        INSERT INTO medical_records (
            record_code, owner_id, pet_id, appointment_id, vet_id,
            pet_name, pet_species, pet_breed, pet_age_at_visit, ailment, intervention,
            vaccines_given, next_vaccine_date, next_vaccine_notes,
            doctor_name, clinic_name, visit_datetime, recorded_by_user_id,
            created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            record_code,
            owner_id,
            pet_id,
            appointment_id,
            vet_id,
            pet_name,
            pet_species,
            pet_breed,
            pet_age_at_visit,
            ailment,
            intervention,
            vaccines_given,
            next_vaccine_date,
            next_vaccine_notes,
            doctor_name,
            clinic_name,
            visit_iso,
            actor["id"],
            now,
            now,
        ),
    )
    db.commit()

    created = db.execute(
        """
        SELECT r.*, u.name AS owner_name, u.email AS owner_email
        FROM medical_records r
        JOIN users u ON u.id = r.owner_id
        WHERE r.id = ?
        """,
        (cursor.lastrowid,),
    ).fetchone()
    return jsonify({"message": "Medical record added to customer's records book.", "record": _enrich_record(created)}), 201


@records_bp.patch("/<int:record_id>")
@login_required(roles=CLINICAL_ROLES)
def update_record(record_id: int):
    """Update a medical record's intervention, vaccines, or next vaccine schedule."""
    db = get_db()
    existing = db.execute("SELECT * FROM medical_records WHERE id = ?", (record_id,)).fetchone()
    if not existing:
        return jsonify({"error": "Medical record not found."}), 404

    data = get_payload()
    pet_age_at_visit = clean_str(data["pet_age_at_visit"], 60) if "pet_age_at_visit" in data else existing["pet_age_at_visit"]
    ailment = clean_str(data["ailment"], 300) if "ailment" in data else existing["ailment"]
    intervention = clean_str(data["intervention"], 2500) if "intervention" in data else existing["intervention"]
    vaccines_given = clean_str(data["vaccines_given"], 500) if "vaccines_given" in data else existing["vaccines_given"]
    next_vaccine_date = clean_str(data["next_vaccine_date"], 30) if "next_vaccine_date" in data else existing["next_vaccine_date"]
    next_vaccine_notes = clean_str(data["next_vaccine_notes"], 300) if "next_vaccine_notes" in data else existing["next_vaccine_notes"]
    doctor_name = clean_str(data["doctor_name"], 120) if "doctor_name" in data else existing["doctor_name"]

    if next_vaccine_date:
        try:
            date.fromisoformat(next_vaccine_date[:10])
            next_vaccine_date = next_vaccine_date[:10]
        except ValueError:
            return jsonify({"error": "next_vaccine_date must be YYYY-MM-DD."}), 400

    db.execute(
        """
        UPDATE medical_records
        SET pet_age_at_visit = ?, ailment = ?, intervention = ?,
            vaccines_given = ?, next_vaccine_date = ?, next_vaccine_notes = ?,
            doctor_name = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            pet_age_at_visit,
            ailment,
            intervention,
            vaccines_given,
            next_vaccine_date,
            next_vaccine_notes,
            doctor_name,
            utc_now_iso(),
            record_id,
        ),
    )
    db.commit()

    updated = db.execute(
        """
        SELECT r.*, u.name AS owner_name, u.email AS owner_email
        FROM medical_records r
        JOIN users u ON u.id = r.owner_id
        WHERE r.id = ?
        """,
        (record_id,),
    ).fetchone()
    return jsonify({"message": "Medical record updated.", "record": _enrich_record(updated)}), 200


@records_bp.delete("/<int:record_id>")
@login_required(roles=("admin",))
def delete_record(record_id: int):
    """Delete a medical record (admin only)."""
    db = get_db()
    existing = db.execute("SELECT id FROM medical_records WHERE id = ?", (record_id,)).fetchone()
    if not existing:
        return jsonify({"error": "Medical record not found."}), 404
    db.execute("DELETE FROM medical_records WHERE id = ?", (record_id,))
    db.commit()
    return jsonify({"message": "Medical record deleted."}), 200
