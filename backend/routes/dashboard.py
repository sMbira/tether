"""Role-based Admin, Staff, and Medical Supplier Dashboard endpoints (/api/dashboard)."""

from __future__ import annotations

import secrets
import sqlite3

from flask import Blueprint, jsonify, request

from backend.auth_utils import get_current_user, hash_password, login_required
from backend.database import compute_supply_status, get_db, row_to_dict, utc_now_iso
from backend.routes.records import compute_vaccine_status
from backend.validators import (
    clean_str,
    get_payload,
    is_valid_email,
    is_valid_phone,
    validate_password_strength,
)

dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/api/dashboard")

DASHBOARD_ROLES = ("admin", "clinic_manager", "finance_manager", "staff", "medical_supplier")
ALL_USER_ROLES = {
    "pet_owner",
    "vet",
    "staff",
    "clinic_manager",
    "finance_manager",
    "medical_supplier",
    "admin",
}
VALID_ORDER_STATUSES = {"pending", "approved", "shipped", "delivered", "cancelled"}


def _generate_order_code() -> str:
    return f"SUP-{secrets.token_hex(3).upper()}"


@dashboard_bp.get("/overview")
@login_required(roles=DASHBOARD_ROLES)
def overview():
    """Return role-appropriate KPI summary for Admin, Staff, and Medical Suppliers."""
    user = get_current_user()
    db = get_db()

    total_supplies = db.execute("SELECT COUNT(*) AS c FROM medical_supplies").fetchone()["c"]
    low_stock_supplies = db.execute(
        "SELECT COUNT(*) AS c FROM medical_supplies WHERE status IN ('low_stock', 'out_of_stock')"
    ).fetchone()["c"]
    pending_orders = db.execute(
        "SELECT COUNT(*) AS c FROM supply_orders WHERE status IN ('pending', 'approved', 'shipped')"
    ).fetchone()["c"]
    delivered_order_value = db.execute(
        "SELECT COALESCE(ROUND(SUM(total_cost), 2), 0.0) AS s FROM supply_orders WHERE status = 'delivered'"
    ).fetchone()["s"]

    metrics = {
        "role": user["role"],
        "medical_supplies_total": total_supplies,
        "medical_supplies_low_stock": low_stock_supplies,
        "supply_orders_active": pending_orders,
        "supply_orders_delivered_value": float(delivered_order_value),
    }

    if user["role"] in ("admin", "clinic_manager", "finance_manager", "staff"):
        total_appts = db.execute("SELECT COUNT(*) AS c FROM appointments").fetchone()["c"]
        awaiting_doctor = db.execute(
            "SELECT COUNT(*) AS c FROM appointments WHERE workflow_stage = 'requested' AND status != 'cancelled'"
        ).fetchone()["c"]
        awaiting_booking_link = db.execute(
            "SELECT COUNT(*) AS c FROM appointments WHERE workflow_stage = 'doctor_assigned' AND status != 'cancelled'"
        ).fetchone()["c"]
        awaiting_full_link = db.execute(
            "SELECT COUNT(*) AS c FROM appointments WHERE workflow_stage = 'booking_paid' AND status != 'cancelled'"
        ).fetchone()["c"]
        pending_appts = db.execute(
            "SELECT COUNT(*) AS c FROM appointments WHERE status = 'pending'"
        ).fetchone()["c"]
        metrics.update(
            {
                "appointments_total": total_appts,
                "appointments_pending": pending_appts,
                "awaiting_doctor_assignment": awaiting_doctor,
                "awaiting_booking_link": awaiting_booking_link,
                "awaiting_full_link": awaiting_full_link,
            }
        )

    if user["role"] in ("admin", "finance_manager"):
        booking_fee_rev = db.execute(
            "SELECT COALESCE(ROUND(SUM(amount), 2), 0.0) AS s FROM payments WHERE payment_type = 'booking_fee' AND status = 'paid'"
        ).fetchone()["s"]
        full_payment_rev = db.execute(
            "SELECT COALESCE(ROUND(SUM(amount), 2), 0.0) AS s FROM payments WHERE payment_type = 'full_payment' AND status = 'paid'"
        ).fetchone()["s"]
        outstanding_balance = db.execute(
            "SELECT COALESCE(ROUND(SUM(balance_due), 2), 0.0) AS s FROM appointments WHERE status != 'cancelled' AND payment_status != 'fully_paid'"
        ).fetchone()["s"]
        metrics.update(
            {
                "booking_fee_revenue": float(booking_fee_rev),
                "full_payment_revenue": float(full_payment_rev),
                "total_revenue": round(float(booking_fee_rev) + float(full_payment_rev), 2),
                "outstanding_balance": float(outstanding_balance),
            }
        )

    if user["role"] in ("admin", "clinic_manager", "staff"):
        open_emergencies = db.execute(
            "SELECT COUNT(*) AS c FROM emergency_requests WHERE status != 'resolved'"
        ).fetchone()["c"]
        new_contacts = db.execute(
            "SELECT COUNT(*) AS c FROM contact_messages WHERE status = 'new'"
        ).fetchone()["c"]
        medical_records_total = db.execute(
            "SELECT COUNT(*) AS c FROM medical_records"
        ).fetchone()["c"]
        vax_dates = db.execute(
            "SELECT next_vaccine_date FROM medical_records WHERE next_vaccine_date != ''"
        ).fetchall()
        vaccines_due_soon_or_overdue = sum(
            1
            for row in vax_dates
            if compute_vaccine_status(row["next_vaccine_date"]) in ("due_soon", "overdue")
        )
        metrics.update(
            {
                "emergencies_open": open_emergencies,
                "contacts_new": new_contacts,
                "medical_records_total": medical_records_total,
                "vaccines_due_attention": vaccines_due_soon_or_overdue,
            }
        )

    if user["role"] == "admin":
        role_rows = db.execute(
            "SELECT role, COUNT(*) AS cnt FROM users GROUP BY role"
        ).fetchall()
        users_by_role = {r["role"]: r["cnt"] for r in role_rows}
        metrics["users_total"] = sum(users_by_role.values())
        metrics["users_by_role"] = users_by_role

    return jsonify({"overview": metrics}), 200


# =========================================================================
# Admin User & Role Management
# =========================================================================


@dashboard_bp.get("/users")
@login_required(roles=("admin",))
def list_users():
    """List platform users with optional role filter (admin only)."""
    db = get_db()
    role = clean_str(request.args.get("role"), 30).lower()
    if role:
        rows = db.execute(
            "SELECT id, name, email, phone, role, created_at FROM users WHERE role = ? ORDER BY created_at DESC, id DESC",
            (role,),
        ).fetchall()
    else:
        rows = db.execute(
            "SELECT id, name, email, phone, role, created_at FROM users ORDER BY created_at DESC, id DESC"
        ).fetchall()
    return jsonify({"count": len(rows), "users": [dict(r) for r in rows]}), 200


@dashboard_bp.post("/users")
@login_required(roles=("admin",))
def create_user():
    """Create a user with any role: admin, staff, medical_supplier, vet, or pet_owner."""
    data = get_payload()
    name = clean_str(data.get("name"), 120)
    email = clean_str(data.get("email"), 254).lower()
    phone = clean_str(data.get("phone"), 40)
    password = str(data.get("password") or "")
    role = clean_str(data.get("role"), 30).lower()

    errors: list[str] = []
    if len(name) < 2:
        errors.append("Name must be at least 2 characters.")
    if not is_valid_email(email):
        errors.append("A valid email address is required.")
    if phone and not is_valid_phone(phone):
        errors.append("Phone number must contain 7 to 15 digits and only valid phone symbols.")
    errors.extend(validate_password_strength(password))
    if role not in ALL_USER_ROLES:
        errors.append(f"Role must be one of: {', '.join(sorted(ALL_USER_ROLES))}.")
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

    user = row_to_dict(
        db.execute(
            "SELECT id, name, email, phone, role, created_at FROM users WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()
    )
    return jsonify({"message": f"User created with role '{role}'.", "user": user}), 201


@dashboard_bp.patch("/users/<int:user_id>")
@login_required(roles=("admin",))
def update_user_role(user_id: int):
    """Update a user's role or contact info (admin only)."""
    db = get_db()
    existing = db.execute(
        "SELECT id, name, email, phone, role, created_at FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    if not existing:
        return jsonify({"error": "User not found."}), 404

    data = get_payload()
    new_role = clean_str(data.get("role"), 30).lower() if "role" in data else existing["role"]
    new_name = clean_str(data.get("name"), 120) if "name" in data else existing["name"]
    new_phone = clean_str(data.get("phone"), 40) if "phone" in data else existing["phone"]

    if new_role not in ALL_USER_ROLES:
        return jsonify({"error": f"Role must be one of: {', '.join(sorted(ALL_USER_ROLES))}."}), 400
    if len(new_name) < 2:
        return jsonify({"error": "Name must be at least 2 characters."}), 400
    if new_phone and not is_valid_phone(new_phone):
        return jsonify({"error": "Phone number must contain 7 to 15 digits and only valid phone symbols."}), 400

    db.execute(
        "UPDATE users SET name = ?, phone = ?, role = ? WHERE id = ?",
        (new_name, new_phone, new_role, user_id),
    )
    db.commit()
    updated = row_to_dict(
        db.execute(
            "SELECT id, name, email, phone, role, created_at FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    )
    return jsonify({"message": "User updated.", "user": updated}), 200


# =========================================================================
# Admin & Staff Payments Ledger
# =========================================================================


@dashboard_bp.get("/payments")
@login_required(roles=("admin", "finance_manager"))
def list_payments():
    """View booking fee and full payment transaction history (admin/finance_manager)."""
    db = get_db()
    payment_type = clean_str(request.args.get("payment_type"), 30).lower()
    if payment_type:
        rows = db.execute(
            """
            SELECT p.*, a.reference_code, a.owner_name, a.pet_name
            FROM payments p
            JOIN appointments a ON a.id = p.appointment_id
            WHERE p.payment_type = ?
            ORDER BY p.created_at DESC, p.id DESC
            """,
            (payment_type,),
        ).fetchall()
    else:
        rows = db.execute(
            """
            SELECT p.*, a.reference_code, a.owner_name, a.pet_name
            FROM payments p
            JOIN appointments a ON a.id = p.appointment_id
            ORDER BY p.created_at DESC, p.id DESC
            """
        ).fetchall()
    return jsonify({"count": len(rows), "payments": [dict(r) for r in rows]}), 200


# =========================================================================
# Medical Supplies Inventory (Admin, Staff, Medical Suppliers)
# =========================================================================


@dashboard_bp.get("/supplies")
@login_required(roles=DASHBOARD_ROLES)
def list_supplies():
    """List veterinary medical supplies (filterable by category, status, or search q)."""
    db = get_db()
    clauses: list[str] = []
    params: list = []

    category = clean_str(request.args.get("category"), 80)
    if category:
        clauses.append("LOWER(category) = LOWER(?)")
        params.append(category)

    status = clean_str(request.args.get("status"), 30).lower()
    if status:
        clauses.append("status = ?")
        params.append(status)

    q = clean_str(request.args.get("q"), 120)
    if q:
        like = f"%{q}%"
        clauses.append("(sku LIKE ? OR name LIKE ? OR category LIKE ? OR supplier_name LIKE ?)")
        params.extend([like, like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = db.execute(
        f"""
        SELECT * FROM medical_supplies
        {where_sql}
        ORDER BY
            CASE status WHEN 'out_of_stock' THEN 1 WHEN 'low_stock' THEN 2 ELSE 3 END,
            name ASC
        """,
        params,
    ).fetchall()
    return jsonify({"count": len(rows), "supplies": [dict(r) for r in rows]}), 200


@dashboard_bp.post("/supplies")
@login_required(roles=("admin", "medical_supplier"))
def create_supply():
    """Add a veterinary medical supply item (admin or medical_supplier)."""
    user = get_current_user()
    data = get_payload()

    sku = clean_str(data.get("sku"), 40).upper()
    name = clean_str(data.get("name"), 160)
    category = clean_str(data.get("category"), 80) or "Consumables"
    supplier_name = clean_str(data.get("supplier_name"), 140) or user["name"]
    expiry_date = clean_str(data.get("expiry_date"), 30)

    errors: list[str] = []
    if len(sku) < 2:
        errors.append("sku is required.")
    if len(name) < 2:
        errors.append("name is required.")

    try:
        unit_price = round(float(data.get("unit_price", 0)), 2)
        if unit_price < 0:
            errors.append("unit_price cannot be negative.")
    except (TypeError, ValueError):
        unit_price = 0.0
        errors.append("unit_price must be a valid number.")

    try:
        stock_quantity = int(data.get("stock_quantity", 0))
        if stock_quantity < 0:
            errors.append("stock_quantity cannot be negative.")
    except (TypeError, ValueError):
        stock_quantity = 0
        errors.append("stock_quantity must be an integer.")

    try:
        reorder_level = int(data.get("reorder_level", 10))
        if reorder_level < 0:
            errors.append("reorder_level cannot be negative.")
    except (TypeError, ValueError):
        reorder_level = 10
        errors.append("reorder_level must be an integer.")

    if errors:
        return jsonify({"error": "Validation failed", "details": errors}), 400

    status = compute_supply_status(stock_quantity, reorder_level)
    now = utc_now_iso()
    db = get_db()
    try:
        cursor = db.execute(
            """
            INSERT INTO medical_supplies (
                sku, name, category, supplier_user_id, supplier_name,
                unit_price, stock_quantity, reorder_level, expiry_date,
                status, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sku,
                name,
                category,
                user["id"] if user["role"] == "medical_supplier" else data.get("supplier_user_id"),
                supplier_name,
                unit_price,
                stock_quantity,
                reorder_level,
                expiry_date,
                status,
                now,
                now,
            ),
        )
        db.commit()
    except sqlite3.IntegrityError:
        return jsonify({"error": f"A medical supply with SKU '{sku}' already exists."}), 409

    supply = row_to_dict(
        db.execute("SELECT * FROM medical_supplies WHERE id = ?", (cursor.lastrowid,)).fetchone()
    )
    return jsonify({"message": "Medical supply added.", "supply": supply}), 201


@dashboard_bp.patch("/supplies/<int:supply_id>")
@login_required(roles=("admin", "medical_supplier"))
def update_supply(supply_id: int):
    """Update stock quantity, pricing, reorder threshold, or expiry date."""
    db = get_db()
    existing = db.execute("SELECT * FROM medical_supplies WHERE id = ?", (supply_id,)).fetchone()
    if not existing:
        return jsonify({"error": "Medical supply not found."}), 404

    data = get_payload()
    errors: list[str] = []

    name = clean_str(data["name"], 160) if "name" in data else existing["name"]
    category = clean_str(data["category"], 80) if "category" in data else existing["category"]
    expiry_date = clean_str(data["expiry_date"], 30) if "expiry_date" in data else existing["expiry_date"]

    try:
        unit_price = round(float(data["unit_price"]), 2) if "unit_price" in data else float(existing["unit_price"])
        if unit_price < 0:
            errors.append("unit_price cannot be negative.")
    except (TypeError, ValueError):
        unit_price = float(existing["unit_price"])
        errors.append("unit_price must be a number.")

    try:
        stock_quantity = int(data["stock_quantity"]) if "stock_quantity" in data else int(existing["stock_quantity"])
        if stock_quantity < 0:
            errors.append("stock_quantity cannot be negative.")
    except (TypeError, ValueError):
        stock_quantity = int(existing["stock_quantity"])
        errors.append("stock_quantity must be an integer.")

    try:
        reorder_level = int(data["reorder_level"]) if "reorder_level" in data else int(existing["reorder_level"])
        if reorder_level < 0:
            errors.append("reorder_level cannot be negative.")
    except (TypeError, ValueError):
        reorder_level = int(existing["reorder_level"])
        errors.append("reorder_level must be an integer.")

    if errors:
        return jsonify({"error": "Validation failed", "details": errors}), 400

    status = compute_supply_status(stock_quantity, reorder_level)
    db.execute(
        """
        UPDATE medical_supplies
        SET name = ?, category = ?, unit_price = ?, stock_quantity = ?,
            reorder_level = ?, expiry_date = ?, status = ?, updated_at = ?
        WHERE id = ?
        """,
        (name, category, unit_price, stock_quantity, reorder_level, expiry_date, status, utc_now_iso(), supply_id),
    )
    db.commit()

    updated = row_to_dict(
        db.execute("SELECT * FROM medical_supplies WHERE id = ?", (supply_id,)).fetchone()
    )
    return jsonify({"message": "Medical supply updated.", "supply": updated}), 200


@dashboard_bp.delete("/supplies/<int:supply_id>")
@login_required(roles=("admin", "medical_supplier"))
def delete_supply(supply_id: int):
    """Delete a medical supply record."""
    db = get_db()
    existing = db.execute("SELECT id FROM medical_supplies WHERE id = ?", (supply_id,)).fetchone()
    if not existing:
        return jsonify({"error": "Medical supply not found."}), 404
    db.execute("DELETE FROM medical_supplies WHERE id = ?", (supply_id,))
    db.commit()
    return jsonify({"message": "Medical supply removed."}), 200


# =========================================================================
# Medical Supply Restock Orders (Staff/Admin request -> Supplier fulfills)
# =========================================================================


@dashboard_bp.get("/supply-orders")
@login_required(roles=DASHBOARD_ROLES)
def list_supply_orders():
    """List medical supply purchase orders."""
    db = get_db()
    status = clean_str(request.args.get("status"), 20).lower()
    clauses: list[str] = []
    params: list = []

    if status:
        clauses.append("o.status = ?")
        params.append(status)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = db.execute(
        f"""
        SELECT o.*, s.sku, s.name AS supply_name, s.category AS supply_category,
               s.supplier_name, req.name AS requested_by_name
        FROM supply_orders o
        JOIN medical_supplies s ON s.id = o.supply_id
        LEFT JOIN users req ON req.id = o.requested_by_user_id
        {where_sql}
        ORDER BY o.created_at DESC, o.id DESC
        """,
        params,
    ).fetchall()
    return jsonify({"count": len(rows), "orders": [dict(r) for r in rows]}), 200


@dashboard_bp.post("/supply-orders")
@login_required(roles=("admin", "clinic_manager", "staff"))
def create_supply_order():
    """Place a restock order for a medical supply item (admin or staff)."""
    user = get_current_user()
    data = get_payload()

    try:
        supply_id = int(data.get("supply_id"))
        quantity = int(data.get("quantity"))
    except (TypeError, ValueError):
        return jsonify({"error": "supply_id and quantity must be valid integers."}), 400

    if quantity <= 0:
        return jsonify({"error": "quantity must be greater than 0."}), 400

    db = get_db()
    supply = db.execute("SELECT * FROM medical_supplies WHERE id = ?", (supply_id,)).fetchone()
    if not supply:
        return jsonify({"error": "Medical supply not found."}), 404

    unit_price = round(float(supply["unit_price"]), 2)
    total_cost = round(unit_price * quantity, 2)
    order_code = _generate_order_code()
    notes = clean_str(data.get("notes"), 500)
    now = utc_now_iso()

    cursor = db.execute(
        """
        INSERT INTO supply_orders (
            order_code, supply_id, supplier_user_id, requested_by_user_id,
            quantity, unit_price, total_cost, status, notes, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)
        """,
        (
            order_code,
            supply_id,
            supply["supplier_user_id"],
            user["id"],
            quantity,
            unit_price,
            total_cost,
            notes,
            now,
            now,
        ),
    )
    db.commit()

    order = row_to_dict(
        db.execute(
            """
            SELECT o.*, s.sku, s.name AS supply_name, s.category AS supply_category,
                   s.supplier_name, req.name AS requested_by_name
            FROM supply_orders o
            JOIN medical_supplies s ON s.id = o.supply_id
            LEFT JOIN users req ON req.id = o.requested_by_user_id
            WHERE o.id = ?
            """,
            (cursor.lastrowid,),
        ).fetchone()
    )
    return jsonify({"message": "Supply restock order placed.", "order": order}), 201


@dashboard_bp.patch("/supply-orders/<int:order_id>")
@login_required(roles=("admin", "medical_supplier"))
def update_supply_order(order_id: int):
    """Approve, ship, deliver, or cancel a supply order; delivery auto-increments clinic stock."""
    db = get_db()
    existing = db.execute("SELECT * FROM supply_orders WHERE id = ?", (order_id,)).fetchone()
    if not existing:
        return jsonify({"error": "Supply order not found."}), 404

    data = get_payload()
    new_status = clean_str(data.get("status"), 20).lower()
    if new_status not in VALID_ORDER_STATUSES:
        return (
            jsonify(
                {"error": f"status must be one of: {', '.join(sorted(VALID_ORDER_STATUSES))}."}
            ),
            400,
        )

    now = utc_now_iso()
    was_delivered = existing["status"] == "delivered"

    db.execute(
        "UPDATE supply_orders SET status = ?, updated_at = ? WHERE id = ?",
        (new_status, now, order_id),
    )

    # Automatically replenish clinic inventory when transitioning to 'delivered'
    if new_status == "delivered" and not was_delivered:
        supply = db.execute(
            "SELECT stock_quantity, reorder_level FROM medical_supplies WHERE id = ?",
            (existing["supply_id"],),
        ).fetchone()
        if supply:
            new_qty = int(supply["stock_quantity"]) + int(existing["quantity"])
            new_inv_status = compute_supply_status(new_qty, int(supply["reorder_level"]))
            db.execute(
                """
                UPDATE medical_supplies
                SET stock_quantity = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_qty, new_inv_status, now, existing["supply_id"]),
            )

    db.commit()
    updated = row_to_dict(
        db.execute(
            """
            SELECT o.*, s.sku, s.name AS supply_name, s.category AS supply_category,
                   s.supplier_name, req.name AS requested_by_name
            FROM supply_orders o
            JOIN medical_supplies s ON s.id = o.supply_id
            LEFT JOIN users req ON req.id = o.requested_by_user_id
            WHERE o.id = ?
            """,
            (order_id,),
        ).fetchone()
    )
    return jsonify({"message": f"Order marked as '{new_status}'.", "order": updated}), 200


# =========================================================================
# Admin & Staff Summarized Pet Medical Records View
# =========================================================================


@dashboard_bp.get("/customers")
@login_required(roles=("admin", "clinic_manager", "staff", "vet"))
def list_registered_customers():
    """Return registered customers with their saved pets for logging medical records."""
    db = get_db()
    owners = db.execute(
        "SELECT id, name, email, phone, role FROM users ORDER BY name ASC"
    ).fetchall()
    pets = db.execute(
        "SELECT id, owner_id, name, species, breed, age_years FROM pets ORDER BY name ASC"
    ).fetchall()
    pets_by_owner: dict[int, list[dict]] = {}
    for p in pets:
        pets_by_owner.setdefault(p["owner_id"], []).append(dict(p))

    customers = []
    for o in owners:
        item = dict(o)
        item["pets"] = pets_by_owner.get(o["id"], [])
        customers.append(item)
    return jsonify({"count": len(customers), "customers": customers}), 200


@dashboard_bp.get("/records-summary")
@login_required(roles=("admin", "clinic_manager", "staff"))
def records_summary():
    """Return a summarized clinical overview of customer medical records for Admins & Staff."""
    db = get_db()
    rows = db.execute(
        """
        SELECT r.*, u.name AS owner_name, u.email AS owner_email
        FROM medical_records r
        JOIN users u ON u.id = r.owner_id
        ORDER BY r.visit_datetime DESC, r.id DESC
        """
    ).fetchall()

    all_records = []
    for row in rows:
        item = dict(row)
        item["vaccine_status"] = compute_vaccine_status(item.get("next_vaccine_date"))
        all_records.append(item)

    # 1. Per-Customer / Per-Pet condensed summary (1 row per pet)
    pet_groups: dict[tuple[int, str], dict] = {}
    ailment_counts: dict[str, int] = {}
    doctor_stats: dict[str, dict] = {}

    vaccines_administered_records = 0
    due_soon_count = 0
    overdue_count = 0
    upcoming_count = 0
    owner_ids: set[int] = set()

    for rec in all_records:
        owner_ids.add(rec["owner_id"])
        if rec["vaccines_given"]:
            vaccines_administered_records += 1

        vst = rec["vaccine_status"]
        if vst == "overdue":
            overdue_count += 1
        elif vst == "due_soon":
            due_soon_count += 1
        elif vst == "upcoming":
            upcoming_count += 1

        ail_key = rec["ailment"].strip()
        ailment_counts[ail_key] = ailment_counts.get(ail_key, 0) + 1

        doc_key = rec["doctor_name"].strip()
        if doc_key not in doctor_stats:
            doctor_stats[doc_key] = {
                "doctor_name": doc_key,
                "clinic_name": rec.get("clinic_name") or "",
                "records_count": 0,
                "last_visit": rec["visit_datetime"],
            }
        doctor_stats[doc_key]["records_count"] += 1

        # Since all_records is sorted newest-first, first occurrence is latest visit
        pet_key = (rec["owner_id"], rec["pet_name"].strip().lower())
        if pet_key not in pet_groups:
            pet_groups[pet_key] = {
                "owner_id": rec["owner_id"],
                "owner_name": rec["owner_name"],
                "owner_email": rec["owner_email"],
                "pet_name": rec["pet_name"],
                "pet_species": rec["pet_species"],
                "latest_age": rec["pet_age_at_visit"],
                "total_interventions": 0,
                "latest_ailment": rec["ailment"],
                "latest_intervention": rec["intervention"],
                "last_vaccines_given": rec["vaccines_given"] or "None",
                "next_vaccine_date": rec["next_vaccine_date"] or "",
                "next_vaccine_notes": rec["next_vaccine_notes"] or "",
                "vaccine_status": rec["vaccine_status"],
                "last_doctor": rec["doctor_name"],
                "last_visit_datetime": rec["visit_datetime"],
            }
        pet_groups[pet_key]["total_interventions"] += 1

    top_ailments = [
        {"ailment": k, "count": v}
        for k, v in sorted(ailment_counts.items(), key=lambda x: (-x[1], x[0]))[:8]
    ]
    doctors_summary = sorted(
        doctor_stats.values(), key=lambda d: (-d["records_count"], d["doctor_name"])
    )

    return (
        jsonify(
            {
                "summary": {
                    "total_records": len(all_records),
                    "unique_pets_treated": len(pet_groups),
                    "registered_customers_with_records": len(owner_ids),
                    "vaccines_administered_entries": vaccines_administered_records,
                    "vaccines_due_soon_30d": due_soon_count,
                    "vaccines_overdue": overdue_count,
                    "vaccines_upcoming": upcoming_count,
                },
                "top_ailments": top_ailments,
                "doctors_summary": doctors_summary,
                "pet_summaries": list(pet_groups.values()),
                "recent_records": all_records[:25],
            }
        ),
        200,
    )
