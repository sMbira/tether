"""Veterinary Directory & Reviews endpoints (/api/vets)."""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from backend.auth_utils import get_current_user, login_required
from backend.database import get_db, recalculate_vet_rating, row_to_dict, utc_now_iso
from backend.validators import (
    clean_str,
    get_payload,
    is_valid_email,
    is_valid_phone,
    parse_bool_query,
)

vets_bp = Blueprint("vets", __name__, url_prefix="/api/vets")


def _serialize_vet(row) -> dict:
    d = dict(row)
    d["offers_telemedicine"] = bool(d["offers_telemedicine"])
    d["offers_home_visits"] = bool(d["offers_home_visits"])
    d["offers_emergency"] = bool(d["offers_emergency"])
    d["is_available"] = bool(d["is_available"])
    return d


@vets_bp.get("")
def list_vets():
    """Search and filter the Tether veterinary directory."""
    db = get_db()
    clauses: list[str] = []
    params: list = []

    q = clean_str(request.args.get("q"), 120)
    if q:
        like = f"%{q}%"
        clauses.append("(name LIKE ? OR clinic_name LIKE ? OR specialty LIKE ? OR location LIKE ? OR bio LIKE ?)")
        params.extend([like, like, like, like, like])

    specialty = clean_str(request.args.get("specialty"), 120)
    if specialty:
        clauses.append("specialty LIKE ?")
        params.append(f"%{specialty}%")

    location = clean_str(request.args.get("location"), 120)
    if location:
        clauses.append("location LIKE ?")
        params.append(f"%{location}%")

    for param_name, col_name in (
        ("telemedicine", "offers_telemedicine"),
        ("home_visits", "offers_home_visits"),
        ("emergency", "offers_emergency"),
        ("available", "is_available"),
    ):
        flag = parse_bool_query(request.args.get(param_name))
        if flag is not None:
            clauses.append(f"{col_name} = ?")
            params.append(1 if flag else 0)

    min_rating_raw = request.args.get("min_rating")
    if min_rating_raw:
        try:
            min_rating = float(min_rating_raw)
            clauses.append("avg_rating >= ?")
            params.append(min_rating)
        except ValueError:
            return jsonify({"error": "min_rating must be a valid number."}), 400

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = db.execute(
        f"SELECT * FROM vets {where_sql} ORDER BY avg_rating DESC, years_experience DESC, id ASC",
        params,
    ).fetchall()

    vets = [_serialize_vet(r) for r in rows]
    return jsonify({"count": len(vets), "vets": vets}), 200


@vets_bp.get("/<int:vet_id>")
def get_vet(vet_id: int):
    """Get a veterinarian profile along with recent reviews."""
    db = get_db()
    row = db.execute("SELECT * FROM vets WHERE id = ?", (vet_id,)).fetchone()
    if not row:
        return jsonify({"error": "Veterinarian not found."}), 404

    reviews = db.execute(
        "SELECT id, vet_id, user_id, reviewer_name, rating, comment, created_at "
        "FROM vet_reviews WHERE vet_id = ? ORDER BY created_at DESC, id DESC",
        (vet_id,),
    ).fetchall()
    vet = _serialize_vet(row)
    vet["reviews"] = [dict(r) for r in reviews]
    return jsonify({"vet": vet}), 200


@vets_bp.post("")
@login_required(roles=("vet", "admin"))
def create_vet():
    """Register a veterinarian listing in the directory (vet or admin only)."""
    user = get_current_user()
    data = get_payload()

    name = clean_str(data.get("name"), 120)
    clinic_name = clean_str(data.get("clinic_name"), 160)
    specialty = clean_str(data.get("specialty"), 120)
    location = clean_str(data.get("location"), 160)
    phone = clean_str(data.get("phone"), 40)
    email = clean_str(data.get("email"), 254).lower()
    bio = clean_str(data.get("bio"), 1500)

    errors: list[str] = []
    if not name:
        errors.append("Veterinarian name is required.")
    if not clinic_name:
        errors.append("Clinic name is required.")
    if not specialty:
        errors.append("Specialty is required.")
    if not location:
        errors.append("Location is required.")
    if not is_valid_phone(phone):
        errors.append("A valid phone number (7 to 15 digits) is required.")
    if not is_valid_email(email):
        errors.append("A valid contact email is required.")

    try:
        years_experience = int(data.get("years_experience", 0))
        if years_experience < 0:
            errors.append("years_experience cannot be negative.")
    except (TypeError, ValueError):
        years_experience = 0
        errors.append("years_experience must be an integer.")

    try:
        consultation_fee = float(data.get("consultation_fee", 50.0))
        if consultation_fee < 0:
            errors.append("consultation_fee cannot be negative.")
    except (TypeError, ValueError):
        consultation_fee = 50.0
        errors.append("consultation_fee must be a number.")

    if errors:
        return jsonify({"error": "Validation failed", "details": errors}), 400

    offers_telemedicine = 1 if bool(data.get("offers_telemedicine", True)) else 0
    offers_home_visits = 1 if bool(data.get("offers_home_visits", False)) else 0
    offers_emergency = 1 if bool(data.get("offers_emergency", False)) else 0
    is_available = 1 if bool(data.get("is_available", True)) else 0

    db = get_db()
    now = utc_now_iso()
    cursor = db.execute(
        """
        INSERT INTO vets (
            user_id, name, clinic_name, specialty, location, phone, email, bio,
            years_experience, consultation_fee, offers_telemedicine,
            offers_home_visits, offers_emergency, is_available, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user["id"],
            name,
            clinic_name,
            specialty,
            location,
            phone,
            email,
            bio,
            years_experience,
            consultation_fee,
            offers_telemedicine,
            offers_home_visits,
            offers_emergency,
            is_available,
            now,
        ),
    )
    db.commit()
    vet = _serialize_vet(db.execute("SELECT * FROM vets WHERE id = ?", (cursor.lastrowid,)).fetchone())
    return jsonify({"message": "Veterinarian added to directory.", "vet": vet}), 201


@vets_bp.get("/<int:vet_id>/reviews")
def list_vet_reviews(vet_id: int):
    """List reviews for a specific veterinarian."""
    db = get_db()
    vet = db.execute("SELECT id, avg_rating, review_count FROM vets WHERE id = ?", (vet_id,)).fetchone()
    if not vet:
        return jsonify({"error": "Veterinarian not found."}), 404

    rows = db.execute(
        "SELECT id, vet_id, user_id, reviewer_name, rating, comment, created_at "
        "FROM vet_reviews WHERE vet_id = ? ORDER BY created_at DESC, id DESC",
        (vet_id,),
    ).fetchall()
    return (
        jsonify(
            {
                "vet_id": vet_id,
                "avg_rating": vet["avg_rating"],
                "review_count": vet["review_count"],
                "reviews": [dict(r) for r in rows],
            }
        ),
        200,
    )


@vets_bp.post("/<int:vet_id>/reviews")
def create_vet_review(vet_id: int):
    """Submit a rating (1-5) and review for a veterinarian."""
    db = get_db()
    vet = db.execute("SELECT id FROM vets WHERE id = ?", (vet_id,)).fetchone()
    if not vet:
        return jsonify({"error": "Veterinarian not found."}), 404

    user = get_current_user()
    data = get_payload()
    reviewer_name = clean_str(data.get("reviewer_name"), 100) or (user["name"] if user else "")
    comment = clean_str(data.get("comment"), 1500)

    errors: list[str] = []
    if len(reviewer_name) < 2:
        errors.append("reviewer_name must be at least 2 characters.")
    if len(comment) < 3:
        errors.append("Review comment must be at least 3 characters.")

    try:
        rating = int(data.get("rating"))
        if rating < 1 or rating > 5:
            errors.append("Rating must be an integer between 1 and 5.")
    except (TypeError, ValueError):
        rating = 0
        errors.append("Rating must be an integer between 1 and 5.")

    if errors:
        return jsonify({"error": "Validation failed", "details": errors}), 400

    now = utc_now_iso()
    cursor = db.execute(
        """
        INSERT INTO vet_reviews (vet_id, user_id, reviewer_name, rating, comment, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (vet_id, user["id"] if user else None, reviewer_name, rating, comment, now),
    )
    recalculate_vet_rating(db, vet_id)
    db.commit()

    review = row_to_dict(
        db.execute("SELECT * FROM vet_reviews WHERE id = ?", (cursor.lastrowid,)).fetchone()
    )
    updated_vet = db.execute(
        "SELECT avg_rating, review_count FROM vets WHERE id = ?", (vet_id,)
    ).fetchone()
    return (
        jsonify(
            {
                "message": "Review submitted.",
                "review": review,
                "avg_rating": updated_vet["avg_rating"],
                "review_count": updated_vet["review_count"],
            }
        ),
        201,
    )
