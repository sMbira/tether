"""Pet profile & shared family pet management endpoints (/api/pets)."""

from __future__ import annotations

import sqlite3

from flask import Blueprint, jsonify

from backend.auth_utils import get_current_user, login_required
from backend.database import (
    generate_pet_code,
    get_db,
    row_to_dict,
    user_has_pet_access,
    utc_now_iso,
)
from backend.validators import clean_str, get_payload, is_valid_email

pets_bp = Blueprint("pets", __name__, url_prefix="/api/pets")


def _parse_optional_float(value, field_name: str, errors: list[str]) -> float | None:
    if value is None or value == "":
        return None
    try:
        num = float(value)
        if num < 0:
            errors.append(f"{field_name} cannot be negative.")
            return None
        return num
    except (TypeError, ValueError):
        errors.append(f"{field_name} must be a valid number.")
        return None


def _enrich_pet(db, pet_row, current_user_id: int) -> dict:
    pet = dict(pet_row)
    owner = db.execute(
        "SELECT id, name, email FROM users WHERE id = ?", (pet["owner_id"],)
    ).fetchone()
    co_rows = db.execute(
        """
        SELECT c.user_id, c.relationship_label, u.name, u.email
        FROM pet_co_owners c
        JOIN users u ON u.id = c.user_id
        WHERE c.pet_id = ?
        ORDER BY c.created_at ASC
        """,
        (pet["id"],),
    ).fetchall()

    co_owners = [dict(r) for r in co_rows]
    pet["primary_owner_name"] = owner["name"] if owner else ""
    pet["primary_owner_email"] = owner["email"] if owner else ""
    pet["co_owners"] = co_owners
    pet["is_primary_owner"] = pet["owner_id"] == current_user_id
    pet["is_shared"] = len(co_owners) > 0
    return pet


def _link_co_owner(db, pet_id: int, user_id: int, relationship_label: str) -> bool:
    """Insert into pet_co_owners if not already linked. Returns True if newly linked."""
    now = utc_now_iso()
    try:
        db.execute(
            """
            INSERT INTO pet_co_owners (pet_id, user_id, relationship_label, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (pet_id, user_id, relationship_label or "Family Member", now),
        )
        db.commit()
        return True
    except sqlite3.IntegrityError:
        return False


@pets_bp.get("")
@login_required()
def list_pets():
    """List pets owned by or shared (co-owned) with the authenticated user."""
    user = get_current_user()
    db = get_db()
    if user["role"] == "admin":
        rows = db.execute("SELECT * FROM pets ORDER BY id DESC").fetchall()
    else:
        rows = db.execute(
            """
            SELECT DISTINCT p.*
            FROM pets p
            LEFT JOIN pet_co_owners c ON c.pet_id = p.id
            WHERE p.owner_id = ? OR c.user_id = ?
            ORDER BY p.id DESC
            """,
            (user["id"], user["id"]),
        ).fetchall()
    return jsonify({"pets": [_enrich_pet(db, r, user["id"]) for r in rows]}), 200


@pets_bp.post("")
@login_required()
def create_pet():
    """Create a new pet profile, or link to an existing family pet if pet_code / existing_owner_email is supplied."""
    user = get_current_user()
    data = get_payload()
    db = get_db()

    link_code = clean_str(data.get("pet_code"), 30).upper()
    existing_owner_email = clean_str(data.get("existing_owner_email"), 254).lower()
    relationship_label = clean_str(data.get("relationship_label"), 60) or "Family Member"

    # Smart cross-account link when Mom adds a pet already in Dad's account
    if link_code or existing_owner_email:
        target_pet = None
        if link_code:
            target_pet = db.execute(
                "SELECT * FROM pets WHERE UPPER(pet_code) = ?", (link_code,)
            ).fetchone()
        elif existing_owner_email:
            if not is_valid_email(existing_owner_email):
                return jsonify({"error": "existing_owner_email must be a valid email address."}), 400
            pet_name_lookup = clean_str(data.get("name"), 100)
            if not pet_name_lookup:
                return jsonify({"error": "Pet name is required to match a pet by family email."}), 400
            target_pet = db.execute(
                """
                SELECT p.*
                FROM pets p
                JOIN users u ON u.id = p.owner_id
                WHERE LOWER(u.email) = ? AND LOWER(p.name) = LOWER(?)
                LIMIT 1
                """,
                (existing_owner_email, pet_name_lookup),
            ).fetchone()

        if not target_pet:
            return (
                jsonify(
                    {
                        "error": "No matching pet found in that family account. Double-check the Pet Share Code or family email + pet name."
                    }
                ),
                404,
            )

        if target_pet["owner_id"] == user["id"]:
            return (
                jsonify(
                    {
                        "message": "This pet is already in your account.",
                        "linked_existing": True,
                        "pet": _enrich_pet(db, target_pet, user["id"]),
                    }
                ),
                200,
            )

        _link_co_owner(db, int(target_pet["id"]), user["id"], relationship_label)
        return (
            jsonify(
                {
                    "message": f"Linked to existing family pet '{target_pet['name']}'! Medical records and bookings are now synced across both accounts.",
                    "linked_existing": True,
                    "pet": _enrich_pet(db, target_pet, user["id"]),
                }
            ),
            200,
        )

    name = clean_str(data.get("name"), 100)
    species = clean_str(data.get("species"), 60)
    breed = clean_str(data.get("breed"), 100)
    caretaker_label = clean_str(data.get("caretaker_label"), 60)
    medical_notes = clean_str(data.get("medical_notes"), 1500)

    errors: list[str] = []
    if not name:
        errors.append("Pet name is required.")
    if not species:
        errors.append("Pet species is required.")
    age_years = _parse_optional_float(data.get("age_years"), "age_years", errors)
    weight_kg = _parse_optional_float(data.get("weight_kg"), "weight_kg", errors)

    if errors:
        return jsonify({"error": "Validation failed", "details": errors}), 400

    pet_code = generate_pet_code()
    now = utc_now_iso()
    cursor = db.execute(
        """
        INSERT INTO pets (
            owner_id, pet_code, name, species, breed, caretaker_label,
            age_years, weight_kg, medical_notes, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (user["id"], pet_code, name, species, breed, caretaker_label, age_years, weight_kg, medical_notes, now),
    )
    db.commit()
    pet_row = db.execute("SELECT * FROM pets WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return (
        jsonify(
            {
                "message": "Pet profile created.",
                "linked_existing": False,
                "pet": _enrich_pet(db, pet_row, user["id"]),
            }
        ),
        201,
    )


@pets_bp.post("/link")
@login_required()
def link_family_pet():
    """Link an existing pet from another family account (by pet_code OR owner_email + pet_name) so both accounts share its records."""
    user = get_current_user()
    data = get_payload()
    db = get_db()

    pet_code = clean_str(data.get("pet_code"), 30).upper()
    owner_email = clean_str(data.get("owner_email"), 254).lower()
    pet_name = clean_str(data.get("pet_name"), 100)
    relationship_label = clean_str(data.get("relationship_label"), 60) or "Family Member"

    target = None
    if pet_code:
        target = db.execute(
            "SELECT * FROM pets WHERE UPPER(pet_code) = ?", (pet_code,)
        ).fetchone()
    elif owner_email and pet_name:
        if not is_valid_email(owner_email):
            return jsonify({"error": "Please enter a valid family account email address."}), 400
        target = db.execute(
            """
            SELECT p.*
            FROM pets p
            JOIN users u ON u.id = p.owner_id
            WHERE LOWER(u.email) = ? AND LOWER(p.name) = LOWER(?)
            LIMIT 1
            """,
            (owner_email, pet_name),
        ).fetchone()
    else:
        return (
            jsonify(
                {
                    "error": "Provide either a Pet Share Code (PET-XXXXXX) or both owner_email and pet_name."
                }
            ),
            400,
        )

    if not target:
        return jsonify({"error": "Matching family pet not found. Verify the Pet Share Code or family email & pet name."}), 404

    if target["owner_id"] == user["id"]:
        return (
            jsonify(
                {
                    "message": "You are already the primary owner of this pet.",
                    "pet": _enrich_pet(db, target, user["id"]),
                }
            ),
            200,
        )

    newly_linked = _link_co_owner(db, int(target["id"]), user["id"], relationship_label)
    msg = (
        f"Success! '{target['name']}' is now linked to your account. All past and future medical records are synced across both accounts."
        if newly_linked
        else f"'{target['name']}' is already linked to your account."
    )
    return jsonify({"message": msg, "pet": _enrich_pet(db, target, user["id"])}), 200


@pets_bp.post("/<int:pet_id>/share")
@login_required()
def share_pet_with_family(pet_id: int):
    """Primary owner invites another registered family member by email so both accounts share this pet & its records."""
    user = get_current_user()
    db = get_db()
    pet = db.execute("SELECT * FROM pets WHERE id = ?", (pet_id,)).fetchone()
    if not pet:
        return jsonify({"error": "Pet not found."}), 404
    if pet["owner_id"] != user["id"] and user["role"] != "admin":
        return jsonify({"error": "Only the primary pet owner can invite family members."}), 403

    data = get_payload()
    email = clean_str(data.get("email"), 254).lower()
    relationship_label = clean_str(data.get("relationship_label"), 60) or "Family Member"
    if not is_valid_email(email):
        return jsonify({"error": "A valid family member email address is required."}), 400

    family_user = db.execute("SELECT id, name, email FROM users WHERE email = ?", (email,)).fetchone()
    if not family_user:
        return jsonify({"error": f"No registered Tether account found for '{email}'. Ask them to create an account first or give them Pet Code {pet['pet_code']}."}), 404
    if family_user["id"] == pet["owner_id"]:
        return jsonify({"error": "That email is already the primary owner of this pet."}), 400

    _link_co_owner(db, pet_id, int(family_user["id"]), relationship_label)
    return (
        jsonify(
            {
                "message": f"Shared '{pet['name']}' and its medical records with {family_user['name']} ({family_user['email']}).",
                "pet": _enrich_pet(db, pet, user["id"]),
            }
        ),
        200,
    )


@pets_bp.get("/<int:pet_id>")
@login_required()
def get_pet(pet_id: int):
    """Retrieve a single pet profile (owned or shared)."""
    user = get_current_user()
    db = get_db()
    pet = db.execute("SELECT * FROM pets WHERE id = ?", (pet_id,)).fetchone()
    if not pet:
        return jsonify({"error": "Pet not found."}), 404
    if not user_has_pet_access(db, user, pet_id):
        return jsonify({"error": "Forbidden."}), 403
    return jsonify({"pet": _enrich_pet(db, pet, user["id"])}), 200


@pets_bp.put("/<int:pet_id>")
@pets_bp.patch("/<int:pet_id>")
@login_required()
def update_pet(pet_id: int):
    """Update a pet profile (owned or shared co-owner)."""
    user = get_current_user()
    db = get_db()
    pet = row_to_dict(db.execute("SELECT * FROM pets WHERE id = ?", (pet_id,)).fetchone())
    if not pet:
        return jsonify({"error": "Pet not found."}), 404
    if not user_has_pet_access(db, user, pet_id):
        return jsonify({"error": "Forbidden."}), 403

    data = get_payload()
    errors: list[str] = []

    name = clean_str(data["name"], 100) if "name" in data else pet["name"]
    species = clean_str(data["species"], 60) if "species" in data else pet["species"]
    breed = clean_str(data["breed"], 100) if "breed" in data else pet["breed"]
    caretaker_label = (
        clean_str(data["caretaker_label"], 60) if "caretaker_label" in data else pet.get("caretaker_label", "")
    )
    medical_notes = (
        clean_str(data["medical_notes"], 1500) if "medical_notes" in data else pet["medical_notes"]
    )
    age_years = (
        _parse_optional_float(data["age_years"], "age_years", errors)
        if "age_years" in data
        else pet["age_years"]
    )
    weight_kg = (
        _parse_optional_float(data["weight_kg"], "weight_kg", errors)
        if "weight_kg" in data
        else pet["weight_kg"]
    )

    if not name:
        errors.append("Pet name cannot be empty.")
    if not species:
        errors.append("Pet species cannot be empty.")
    if errors:
        return jsonify({"error": "Validation failed", "details": errors}), 400

    db.execute(
        """
        UPDATE pets
        SET name = ?, species = ?, breed = ?, caretaker_label = ?,
            age_years = ?, weight_kg = ?, medical_notes = ?
        WHERE id = ?
        """,
        (name, species, breed, caretaker_label, age_years, weight_kg, medical_notes, pet_id),
    )
    db.commit()
    updated = db.execute("SELECT * FROM pets WHERE id = ?", (pet_id,)).fetchone()
    return jsonify({"message": "Pet profile updated.", "pet": _enrich_pet(db, updated, user["id"])}), 200


@pets_bp.delete("/<int:pet_id>")
@login_required()
def delete_pet(pet_id: int):
    """Delete a pet (primary owner/admin) or unlink shared access (co-owner)."""
    user = get_current_user()
    db = get_db()
    pet = db.execute("SELECT * FROM pets WHERE id = ?", (pet_id,)).fetchone()
    if not pet:
        return jsonify({"error": "Pet not found."}), 404

    if pet["owner_id"] == user["id"] or user["role"] == "admin":
        db.execute("DELETE FROM pets WHERE id = ?", (pet_id,))
        db.commit()
        return jsonify({"message": "Pet profile deleted."}), 200

    # If co-owner, unlink only their own shared access
    link = db.execute(
        "SELECT id FROM pet_co_owners WHERE pet_id = ? AND user_id = ?",
        (pet_id, user["id"]),
    ).fetchone()
    if link:
        db.execute("DELETE FROM pet_co_owners WHERE id = ?", (link["id"],))
        db.commit()
        return jsonify({"message": "Unlinked shared family pet from your account."}), 200

    return jsonify({"error": "Forbidden."}), 403
