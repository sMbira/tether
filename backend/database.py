"""SQLite database connection, schema initialization, migrations, and seed data for Tether."""

from __future__ import annotations

import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flask import Flask, current_app, g
from werkzeug.security import generate_password_hash


def generate_pet_code() -> str:
    """Generate a human-friendly unique Pet Share Code (e.g. PET-A1B2C3)."""
    return f"PET-{secrets.token_hex(3).upper()}"


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    phone TEXT DEFAULT '',
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'pet_owner'
        CHECK (role IN ('pet_owner', 'vet', 'staff', 'clinic_manager', 'finance_manager', 'medical_supplier', 'admin')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL,
    pet_code TEXT DEFAULT '',
    name TEXT NOT NULL,
    species TEXT NOT NULL,
    breed TEXT DEFAULT '',
    caretaker_label TEXT DEFAULT '',
    age_years REAL,
    weight_kg REAL,
    medical_notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (owner_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS pet_co_owners (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pet_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    relationship_label TEXT DEFAULT 'Family Member',
    created_at TEXT NOT NULL,
    UNIQUE (pet_id, user_id),
    FOREIGN KEY (pet_id) REFERENCES pets (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS vets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    name TEXT NOT NULL,
    clinic_name TEXT NOT NULL,
    specialty TEXT NOT NULL,
    location TEXT NOT NULL,
    phone TEXT NOT NULL,
    email TEXT NOT NULL,
    bio TEXT DEFAULT '',
    years_experience INTEGER NOT NULL DEFAULT 0,
    consultation_fee REAL NOT NULL DEFAULT 50.0,
    offers_telemedicine INTEGER NOT NULL DEFAULT 1,
    offers_home_visits INTEGER NOT NULL DEFAULT 0,
    offers_emergency INTEGER NOT NULL DEFAULT 0,
    is_available INTEGER NOT NULL DEFAULT 1,
    avg_rating REAL NOT NULL DEFAULT 0.0,
    review_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS vet_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vet_id INTEGER NOT NULL,
    user_id INTEGER,
    reviewer_name TEXT NOT NULL,
    rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    comment TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (vet_id) REFERENCES vets (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS appointments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reference_code TEXT NOT NULL UNIQUE,
    user_id INTEGER NOT NULL,
    pet_id INTEGER,
    vet_id INTEGER NOT NULL,
    owner_name TEXT NOT NULL,
    owner_email TEXT NOT NULL,
    owner_phone TEXT NOT NULL,
    pet_name TEXT NOT NULL,
    pet_species TEXT NOT NULL,
    service_type TEXT NOT NULL CHECK (service_type IN ('in_clinic', 'telemedicine', 'home_visit')),
    scheduled_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'confirmed', 'completed', 'cancelled')),
    visit_address TEXT DEFAULT '',
    meeting_url TEXT DEFAULT '',
    reason TEXT NOT NULL,
    notes TEXT DEFAULT '',
    booking_fee REAL NOT NULL DEFAULT 15.0,
    consultation_fee REAL NOT NULL DEFAULT 50.0,
    total_amount REAL NOT NULL DEFAULT 65.0,
    amount_paid REAL NOT NULL DEFAULT 0.0,
    balance_due REAL NOT NULL DEFAULT 65.0,
    payment_status TEXT NOT NULL DEFAULT 'unpaid'
        CHECK (payment_status IN ('unpaid', 'booking_paid', 'fully_paid', 'refunded')),
    payment_method TEXT NOT NULL DEFAULT 'card',
    booking_receipt_number TEXT DEFAULT '',
    full_receipt_number TEXT DEFAULT '',
    booking_paid_at TEXT DEFAULT '',
    full_paid_at TEXT DEFAULT '',
    workflow_stage TEXT NOT NULL DEFAULT 'requested',
    assigned_by_user_id INTEGER,
    doctor_assigned_at TEXT DEFAULT '',
    assignment_notes TEXT DEFAULT '',
    booking_payment_token TEXT DEFAULT '',
    booking_payment_url TEXT DEFAULT '',
    booking_link_sent_at TEXT DEFAULT '',
    full_payment_token TEXT DEFAULT '',
    full_payment_url TEXT DEFAULT '',
    full_link_sent_at TEXT DEFAULT '',
    finance_approved_by INTEGER,
    finance_notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (pet_id) REFERENCES pets (id) ON DELETE SET NULL,
    FOREIGN KEY (vet_id) REFERENCES vets (id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    receipt_number TEXT NOT NULL UNIQUE,
    appointment_id INTEGER NOT NULL,
    user_id INTEGER,
    payment_type TEXT NOT NULL CHECK (payment_type IN ('booking_fee', 'full_payment')),
    amount REAL NOT NULL,
    payment_method TEXT NOT NULL DEFAULT 'card',
    status TEXT NOT NULL DEFAULT 'paid' CHECK (status IN ('paid', 'refunded')),
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (appointment_id) REFERENCES appointments (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS educational_resources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    species TEXT NOT NULL DEFAULT 'All Pets',
    summary TEXT NOT NULL,
    content TEXT NOT NULL,
    author_name TEXT NOT NULL,
    read_time_minutes INTEGER NOT NULL DEFAULT 5,
    published_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS emergency_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_code TEXT NOT NULL UNIQUE,
    user_id INTEGER,
    assigned_vet_id INTEGER,
    owner_name TEXT NOT NULL,
    owner_phone TEXT NOT NULL,
    pet_name TEXT NOT NULL,
    pet_species TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('critical', 'urgent', 'moderate')),
    symptoms TEXT NOT NULL,
    location TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'dispatched', 'in_progress', 'resolved')),
    triage_guidance TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE SET NULL,
    FOREIGN KEY (assigned_vet_id) REFERENCES vets (id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS contact_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    subject TEXT NOT NULL,
    message TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'read', 'resolved')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS medical_supplies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sku TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    supplier_user_id INTEGER,
    supplier_name TEXT NOT NULL,
    unit_price REAL NOT NULL DEFAULT 0.0,
    stock_quantity INTEGER NOT NULL DEFAULT 0,
    reorder_level INTEGER NOT NULL DEFAULT 10,
    expiry_date TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'in_stock' CHECK (status IN ('in_stock', 'low_stock', 'out_of_stock')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (supplier_user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS supply_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_code TEXT NOT NULL UNIQUE,
    supply_id INTEGER NOT NULL,
    supplier_user_id INTEGER,
    requested_by_user_id INTEGER,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price REAL NOT NULL DEFAULT 0.0,
    total_cost REAL NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'shipped', 'delivered', 'cancelled')),
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (supply_id) REFERENCES medical_supplies (id) ON DELETE CASCADE,
    FOREIGN KEY (supplier_user_id) REFERENCES users (id) ON DELETE SET NULL,
    FOREIGN KEY (requested_by_user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS medical_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    record_code TEXT NOT NULL UNIQUE,
    owner_id INTEGER NOT NULL,
    pet_id INTEGER,
    appointment_id INTEGER,
    vet_id INTEGER,
    pet_name TEXT NOT NULL,
    pet_species TEXT NOT NULL,
    pet_age_at_visit TEXT NOT NULL,
    ailment TEXT NOT NULL,
    intervention TEXT NOT NULL,
    vaccines_given TEXT DEFAULT '',
    next_vaccine_date TEXT DEFAULT '',
    next_vaccine_notes TEXT DEFAULT '',
    doctor_name TEXT NOT NULL,
    clinic_name TEXT DEFAULT '',
    visit_datetime TEXT NOT NULL,
    recorded_by_user_id INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (owner_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (pet_id) REFERENCES pets (id) ON DELETE SET NULL,
    FOREIGN KEY (appointment_id) REFERENCES appointments (id) ON DELETE SET NULL,
    FOREIGN KEY (vet_id) REFERENCES vets (id) ON DELETE SET NULL,
    FOREIGN KEY (recorded_by_user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_pets_owner ON pets (owner_id);
CREATE INDEX IF NOT EXISTS idx_vets_specialty ON vets (specialty);
CREATE INDEX IF NOT EXISTS idx_vets_location ON vets (location);
CREATE INDEX IF NOT EXISTS idx_reviews_vet ON vet_reviews (vet_id);
CREATE INDEX IF NOT EXISTS idx_appointments_vet_time ON appointments (vet_id, scheduled_at);
CREATE INDEX IF NOT EXISTS idx_appointments_email ON appointments (owner_email);
CREATE INDEX IF NOT EXISTS idx_appointments_user ON appointments (user_id);
CREATE INDEX IF NOT EXISTS idx_payments_appointment ON payments (appointment_id);
CREATE INDEX IF NOT EXISTS idx_resources_category ON educational_resources (category);
CREATE INDEX IF NOT EXISTS idx_emergencies_status ON emergency_requests (status);
CREATE INDEX IF NOT EXISTS idx_supplies_supplier ON medical_supplies (supplier_user_id);
CREATE INDEX IF NOT EXISTS idx_supply_orders_status ON supply_orders (status);
CREATE INDEX IF NOT EXISTS idx_medical_records_owner ON medical_records (owner_id);
CREATE INDEX IF NOT EXISTS idx_medical_records_visit ON medical_records (visit_datetime);
CREATE INDEX IF NOT EXISTS idx_medical_records_next_vax ON medical_records (next_vaccine_date);
CREATE INDEX IF NOT EXISTS idx_pet_co_owners_user ON pet_co_owners (user_id);
CREATE INDEX IF NOT EXISTS idx_pet_co_owners_pet ON pet_co_owners (pet_id);
"""


def get_accessible_pet_ids(conn: sqlite3.Connection, user_id: int) -> list[int]:
    """Return all pet IDs owned directly by or shared (co-owned) with user_id."""
    rows = conn.execute(
        """
        SELECT id FROM pets WHERE owner_id = ?
        UNION
        SELECT pet_id AS id FROM pet_co_owners WHERE user_id = ?
        """,
        (user_id, user_id),
    ).fetchall()
    return [int(r["id"]) for r in rows]


def user_has_pet_access(conn: sqlite3.Connection, user: dict, pet_id: int) -> bool:
    """Return True if user owns, co-owns, or has clinical/admin privileges for pet_id."""
    if user["role"] in ("admin", "staff", "vet"):
        return True
    row = conn.execute(
        """
        SELECT 1 FROM pets WHERE id = ? AND owner_id = ?
        UNION
        SELECT 1 FROM pet_co_owners WHERE pet_id = ? AND user_id = ?
        LIMIT 1
        """,
        (pet_id, user["id"], pet_id, user["id"]),
    ).fetchone()
    return row is not None


def compute_supply_status(stock_quantity: int, reorder_level: int) -> str:
    """Derive inventory status from quantity and reorder threshold."""
    if stock_quantity <= 0:
        return "out_of_stock"
    if stock_quantity <= reorder_level:
        return "low_stock"
    return "in_stock"


def get_db() -> sqlite3.Connection:
    """Get a per-request SQLite connection with row access by column name."""
    if "db" not in g:
        db_path = current_app.config["DATABASE_PATH"]
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        g.db = conn
    return g.db


def close_db(_exc: BaseException | None = None) -> None:
    """Close the per-request database connection."""
    conn: sqlite3.Connection | None = g.pop("db", None)
    if conn is not None:
        conn.close()


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    """Convert a sqlite3.Row into a plain dict."""
    if row is None:
        return None
    return dict(row)


def recalculate_vet_rating(conn: sqlite3.Connection, vet_id: int) -> None:
    """Update avg_rating and review_count on the vets table from vet_reviews."""
    stats = conn.execute(
        "SELECT COUNT(*) AS cnt, COALESCE(ROUND(AVG(rating), 2), 0.0) AS avg_r "
        "FROM vet_reviews WHERE vet_id = ?",
        (vet_id,),
    ).fetchone()
    conn.execute(
        "UPDATE vets SET avg_rating = ?, review_count = ? WHERE id = ?",
        (float(stats["avg_r"]), int(stats["cnt"]), vet_id),
    )


def _apply_migrations(conn: sqlite3.Connection) -> None:
    """Upgrade older SQLite databases in-place if new columns or roles are missing."""
    # 1. Upgrade users CHECK constraint if 'clinic_manager' or 'finance_manager' is missing
    user_table_row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='users'"
    ).fetchone()
    if user_table_row and "finance_manager" not in (user_table_row["sql"] or ""):
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.executescript(
            """
            CREATE TABLE users_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                phone TEXT DEFAULT '',
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'pet_owner'
                    CHECK (role IN ('pet_owner', 'vet', 'staff', 'clinic_manager', 'finance_manager', 'medical_supplier', 'admin')),
                created_at TEXT NOT NULL
            );
            INSERT INTO users_new (id, name, email, phone, password_hash, role, created_at)
            SELECT id, name, email, phone, password_hash, role, created_at FROM users;
            DROP TABLE users;
            ALTER TABLE users_new RENAME TO users;
            """
        )
        conn.execute("PRAGMA foreign_keys = ON;")

    # 2. Add payment/receipt, pet_breed, multi-pet & workflow columns to appointments if missing
    appt_cols = {
        row["name"] for row in conn.execute("PRAGMA table_info(appointments)").fetchall()
    }
    extra_cols = [
        ("pet_breed", "TEXT DEFAULT ''"),
        ("pet_ids_json", "TEXT DEFAULT '[]'"),
        ("pets_count", "INTEGER NOT NULL DEFAULT 1"),
        ("pets_summary", "TEXT DEFAULT ''"),
        ("booking_fee", "REAL NOT NULL DEFAULT 15.0"),
        ("consultation_fee", "REAL NOT NULL DEFAULT 50.0"),
        ("total_amount", "REAL NOT NULL DEFAULT 65.0"),
        ("amount_paid", "REAL NOT NULL DEFAULT 0.0"),
        ("balance_due", "REAL NOT NULL DEFAULT 65.0"),
        ("payment_status", "TEXT NOT NULL DEFAULT 'unpaid'"),
        ("payment_method", "TEXT NOT NULL DEFAULT 'card'"),
        ("booking_receipt_number", "TEXT DEFAULT ''"),
        ("full_receipt_number", "TEXT DEFAULT ''"),
        ("booking_paid_at", "TEXT DEFAULT ''"),
        ("full_paid_at", "TEXT DEFAULT ''"),
        ("workflow_stage", "TEXT NOT NULL DEFAULT 'requested'"),
        ("assigned_by_user_id", "INTEGER"),
        ("doctor_assigned_at", "TEXT DEFAULT ''"),
        ("assignment_notes", "TEXT DEFAULT ''"),
        ("booking_payment_token", "TEXT DEFAULT ''"),
        ("booking_payment_url", "TEXT DEFAULT ''"),
        ("booking_link_sent_at", "TEXT DEFAULT ''"),
        ("full_payment_token", "TEXT DEFAULT ''"),
        ("full_payment_url", "TEXT DEFAULT ''"),
        ("full_link_sent_at", "TEXT DEFAULT ''"),
        ("finance_approved_by", "INTEGER"),
        ("finance_notes", "TEXT DEFAULT ''"),
    ]
    for col_name, col_def in extra_cols:
        if col_name not in appt_cols:
            conn.execute(f"ALTER TABLE appointments ADD COLUMN {col_name} {col_def}")

    # 3. Add pet_breed column to emergency_requests and medical_records if missing
    for tbl in ("emergency_requests", "medical_records"):
        cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
        if "pet_breed" not in cols:
            conn.execute(f"ALTER TABLE {tbl} ADD COLUMN pet_breed TEXT DEFAULT ''")

    # 4. Add pet_code & caretaker_label columns to pets and backfill missing pet_code
    pet_cols = {row["name"] for row in conn.execute("PRAGMA table_info(pets)").fetchall()}
    if "pet_code" not in pet_cols:
        conn.execute("ALTER TABLE pets ADD COLUMN pet_code TEXT DEFAULT ''")
    if "caretaker_label" not in pet_cols:
        conn.execute("ALTER TABLE pets ADD COLUMN caretaker_label TEXT DEFAULT ''")

    missing_codes = conn.execute(
        "SELECT id FROM pets WHERE pet_code IS NULL OR pet_code = ''"
    ).fetchall()
    for row in missing_codes:
        conn.execute(
            "UPDATE pets SET pet_code = ? WHERE id = ?",
            (generate_pet_code(), row["id"]),
        )
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_pets_code ON pets (pet_code) WHERE pet_code != ''")


def seed_database(conn: sqlite3.Connection) -> None:
    """Populate initial realistic Tether accounts, vets, resources, and medical supplies."""
    now = utc_now_iso()

    # Seed default Admin, Clinic Manager, Finance Manager, Staff, Medical Supplier & demo Pet Owner
    default_accounts = [
        ("Tether Admin", "admin@tether.vet", "(123) 456-7890", "TetherAdmin123!", "admin"),
        ("Dr. Grace Wanjiku (Clinic Manager)", "manager@tether.vet", "(123) 555-0200", "TetherManager123!", "clinic_manager"),
        ("Kevin Otieno (Finance Manager)", "finance@tether.vet", "(123) 555-0300", "TetherFinance123!", "finance_manager"),
        ("Maya Brooks (Clinic Staff)", "staff@tether.vet", "(123) 555-0210", "TetherStaff123!", "staff"),
        ("VetMed Pharma Supplies", "supplier@tether.vet", "(123) 555-0880", "TetherSupply123!", "medical_supplier"),
        ("Jordan Carter", "owner@tether.vet", "(123) 555-0345", "TetherOwner123!", "pet_owner"),
    ]
    for name, email, phone, raw_pw, role in default_accounts:
        exists = conn.execute(
            "SELECT id FROM users WHERE email = ? LIMIT 1", (email,)
        ).fetchone()
        if not exists:
            conn.execute(
                """
                INSERT INTO users (name, email, phone, password_hash, role, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (name, email, phone, generate_password_hash(raw_pw), role, now),
            )

    supplier_user = conn.execute(
        "SELECT id, name FROM users WHERE role = 'medical_supplier' LIMIT 1"
    ).fetchone()
    staff_user = conn.execute(
        "SELECT id FROM users WHERE role = 'staff' LIMIT 1"
    ).fetchone()

    # Seed veterinarians if directory is empty
    vet_count = conn.execute("SELECT COUNT(*) AS cnt FROM vets").fetchone()["cnt"]
    if vet_count == 0:
        sample_vets = [
            (
                "Dr. Amina Okafor",
                "GreenPaws Veterinary Clinic",
                "General Practice & Preventive Care",
                "Vet City - Downtown",
                "(123) 555-0101",
                "amina.okafor@greenpaws.vet",
                "12 years caring for dogs, cats, and small companions with a focus on wellness and nutrition.",
                12,
                55.0,
                1,
                1,
                0,
                1,
                now,
            ),
            (
                "Dr. Daniel Chen",
                "Harbor 24/7 Animal Emergency Center",
                "Emergency & Critical Care",
                "Vet City - Northside",
                "(123) 555-0199",
                "daniel.chen@harborer.vet",
                "Board-certified emergency veterinarian providing 24/7 urgent trauma and toxicology stabilization.",
                15,
                95.0,
                1,
                0,
                1,
                1,
                now,
            ),
            (
                "Dr. Sofia Morales",
                "ComfortCare Mobile Vets",
                "Home Visits & Senior Pet Care",
                "Vet City - Westside",
                "(123) 555-0142",
                "sofia.morales@comfortcare.vet",
                "Specializes in stress-free in-home checkups, vaccinations, and geriatric mobility support.",
                9,
                75.0,
                1,
                1,
                0,
                1,
                now,
            ),
            (
                "Dr. Marcus Patel",
                "Claw & Feather Exotic Clinic",
                "Exotic Pets & Dermatology",
                "Vet City - Eastside",
                "(123) 555-0167",
                "marcus.patel@clawfeather.vet",
                "Experienced with birds, rabbits, reptiles, and complex allergy or skin cases.",
                8,
                65.0,
                1,
                0,
                0,
                1,
                now,
            ),
            (
                "Dr. Hannah Lindqvist",
                "Lifeline 24/7 Pet Trauma Hospital",
                "Emergency Surgery & Cardiology",
                "Vet City - Central",
                "(123) 555-0911",
                "hannah.lindqvist@lifelinevet.org",
                "24/7 rapid response veterinary surgeon and cardiac care specialist.",
                14,
                110.0,
                1,
                1,
                1,
                1,
                now,
            ),
        ]
        conn.executemany(
            """
            INSERT INTO vets (
                name, clinic_name, specialty, location, phone, email, bio,
                years_experience, consultation_fee, offers_telemedicine,
                offers_home_visits, offers_emergency, is_available, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            sample_vets,
        )

        sample_reviews = [
            (1, "Jordan M.", 5, "Dr. Okafor was super patient with our puppy's first checkup.", now),
            (1, "Priya K.", 5, "Quick online booking and thorough wellness plan.", now),
            (2, "Sam R.", 5, "Saved our dog late at night—incredible 24/7 emergency response.", now),
            (3, "Elena T.", 5, "Home visit was calm and stress-free for our senior cat.", now),
            (4, "Chris W.", 4, "Very knowledgeable about rabbit nutrition and skin care.", now),
            (5, "Maya L.", 5, "Fast emergency triage and compassionate follow-up.", now),
        ]
        conn.executemany(
            """
            INSERT INTO vet_reviews (vet_id, reviewer_name, rating, comment, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            sample_reviews,
        )
        for vid in range(1, 6):
            recalculate_vet_rating(conn, vid)

    # Seed educational resources if empty
    resource_count = conn.execute(
        "SELECT COUNT(*) AS cnt FROM educational_resources"
    ).fetchone()["cnt"]
    if resource_count == 0:
        sample_resources = [
            (
                "essential-puppy-vaccination-schedule",
                "Essential Puppy & Kitten Vaccination Schedule",
                "Preventive Care",
                "Dogs & Cats",
                "A clear timeline of core vaccines from 6 weeks through adulthood to keep young pets protected.",
                (
                    "Core vaccinations protect puppies and kittens against serious, preventable illnesses "
                    "such as rabies, distemper, parvovirus, and panleukopenia. Begin at 6–8 weeks of age, "
                    "repeat boosters every 3–4 weeks until 16 weeks, and schedule annual wellness reviews "
                    "with your veterinarian."
                ),
                "Dr. Amina Okafor",
                4,
                now,
            ),
            (
                "preparing-for-telemedicine-vet-visit",
                "How to Prepare for a Telemedicine Vet Consultation",
                "Telemedicine",
                "All Pets",
                "Tips on lighting, symptom logs, and camera angles so your virtual vet visit is as effective as possible.",
                (
                    "Before your video consultation, jot down when symptoms started, appetite or behavior "
                    "changes, and current medications. Choose a well-lit, quiet room, have a family member "
                    "help hold your pet comfortably, and take close-up photos of any skin irritation or "
                    "wounds beforehand."
                ),
                "Dr. Sofia Morales",
                3,
                now,
            ),
            (
                "recognizing-pet-emergencies",
                "Recognizing Pet Emergencies: When to Seek 24/7 Care",
                "Emergency Care",
                "All Pets",
                "Warning signs that require immediate emergency veterinary attention versus a routine checkup.",
                (
                    "Seek immediate emergency care if your pet experiences difficulty breathing, collapse, "
                    "repeated vomiting or inability to keep water down, suspected toxin ingestion (chocolate, "
                    "grapes, xylitol, lilies), seizures, uncontrolled bleeding, or sudden abdominal swelling."
                ),
                "Dr. Daniel Chen",
                5,
                now,
            ),
            (
                "senior-pet-comfort-at-home",
                "Creating a Comfortable Home for Senior Pets",
                "Wellness & Nutrition",
                "Dogs & Cats",
                "Simple adjustments to bedding, mobility, and diet that dramatically improve quality of life.",
                (
                    "Older pets benefit from orthopedic bedding, non-slip rugs on hardwood floors, raised "
                    "food bowls, and twice-yearly wellness exams. Consider scheduling home visits to avoid "
                    "travel stress for arthritic or anxious companions."
                ),
                "Dr. Sofia Morales",
                6,
                now,
            ),
        ]
        conn.executemany(
            """
            INSERT INTO educational_resources (
                slug, title, category, species, summary, content,
                author_name, read_time_minutes, published_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            sample_resources,
        )

    # Seed medical supplies & sample purchase orders
    supply_count = conn.execute(
        "SELECT COUNT(*) AS cnt FROM medical_supplies"
    ).fetchone()["cnt"]
    if supply_count == 0 and supplier_user:
        sup_id = supplier_user["id"]
        sup_name = supplier_user["name"]
        sample_supplies = [
            ("VAX-RAB-10", "Rabies Core Vaccine (10-dose Vial)", "Vaccines", sup_id, sup_name, 42.0, 28, 10, "2027-08-31"),
            ("MED-AMX-250", "Amoxicillin Vet 250mg Tablets (Box/100)", "Medications", sup_id, sup_name, 34.5, 8, 12, "2027-05-15"),
            ("SRG-SUT-30", "Sterile Absorbable Suture Kit (Pack/24)", "Surgical", sup_id, sup_name, 58.0, 15, 8, "2028-01-30"),
            ("DIAG-THM-01", "Digital Veterinary Thermometer", "Diagnostics", sup_id, sup_name, 19.0, 4, 6, ""),
            ("CON-IVF-500", "Lactated Ringer's IV Fluid 500mL (Case/12)", "Consumables", sup_id, sup_name, 48.0, 0, 5, "2027-11-20"),
        ]
        for sku, name, category, s_uid, s_name, price, qty, reorder, expiry in sample_supplies:
            status = compute_supply_status(qty, reorder)
            conn.execute(
                """
                INSERT INTO medical_supplies (
                    sku, name, category, supplier_user_id, supplier_name,
                    unit_price, stock_quantity, reorder_level, expiry_date,
                    status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (sku, name, category, s_uid, s_name, price, qty, reorder, expiry, status, now, now),
            )

        # Seed two sample restock orders
        first_low = conn.execute(
            "SELECT id, unit_price FROM medical_supplies WHERE sku = 'MED-AMX-250'"
        ).fetchone()
        out_item = conn.execute(
            "SELECT id, unit_price FROM medical_supplies WHERE sku = 'CON-IVF-500'"
        ).fetchone()
        req_uid = staff_user["id"] if staff_user else sup_id
        if first_low:
            conn.execute(
                """
                INSERT INTO supply_orders (
                    order_code, supply_id, supplier_user_id, requested_by_user_id,
                    quantity, unit_price, total_cost, status, notes, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)
                """,
                (
                    "SUP-1001",
                    first_low["id"],
                    sup_id,
                    req_uid,
                    20,
                    first_low["unit_price"],
                    round(20 * first_low["unit_price"], 2),
                    "Restock before next week's clinic schedule",
                    now,
                    now,
                ),
            )
        if out_item:
            conn.execute(
                """
                INSERT INTO supply_orders (
                    order_code, supply_id, supplier_user_id, requested_by_user_id,
                    quantity, unit_price, total_cost, status, notes, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'approved', ?, ?, ?)
                """,
                (
                    "SUP-1002",
                    out_item["id"],
                    sup_id,
                    req_uid,
                    10,
                    out_item["unit_price"],
                    round(10 * out_item["unit_price"], 2),
                    "Urgent ER replenishment",
                    now,
                    now,
                ),
            )

    # Seed sample pet medical records book entries for the demo registered customer
    records_count = conn.execute(
        "SELECT COUNT(*) AS cnt FROM medical_records"
    ).fetchone()["cnt"]
    demo_owner = conn.execute(
        "SELECT id FROM users WHERE email = 'owner@tether.vet' LIMIT 1"
    ).fetchone()
    if records_count == 0 and demo_owner:
        owner_id = demo_owner["id"]
        # Ensure demo owner has 2 pets
        existing_pets = conn.execute(
            "SELECT id, name FROM pets WHERE owner_id = ?", (owner_id,)
        ).fetchall()
        pet_map = {r["name"]: r["id"] for r in existing_pets}
        if "Bella" not in pet_map:
            cur = conn.execute(
                """
                INSERT INTO pets (owner_id, pet_code, name, species, breed, caretaker_label, age_years, weight_kg, medical_notes, created_at)
                VALUES (?, ?, 'Bella', 'Dog', 'Golden Retriever', 'Dad''s Pet', 3.0, 27.5, 'Mild seasonal ear sensitivity', ?)
                """,
                (owner_id, generate_pet_code(), now),
            )
            pet_map["Bella"] = cur.lastrowid
        if "Whiskers" not in pet_map:
            cur = conn.execute(
                """
                INSERT INTO pets (owner_id, pet_code, name, species, breed, caretaker_label, age_years, weight_kg, medical_notes, created_at)
                VALUES (?, ?, 'Whiskers', 'Cat', 'Domestic Shorthair (Mixed)', 'Mom''s Pet', 5.0, 4.6, 'Indoor cat; annual wellness', ?)
                """,
                (owner_id, generate_pet_code(), now),
            )
            pet_map["Whiskers"] = cur.lastrowid

        staff_rec_id = staff_user["id"] if staff_user else None
        sample_records = [
            (
                "MED-202601",
                owner_id,
                pet_map["Bella"],
                None,
                1,
                "Bella",
                "Dog",
                "2.5 years",
                "Otitis Externa (Bacterial Ear Infection)",
                "Gentle otic ear canal flush, cytology swab, prescribed topical antibiotic ear drops twice daily for 10 days.",
                "Rabies (1-Year Booster), DHPP Core",
                "2027-01-05",
                "Annual Rabies & DHPP Booster",
                "Dr. Amina Okafor",
                "GreenPaws Veterinary Clinic",
                "2026-06-14T10:30:00",
                staff_rec_id,
                now,
                now,
            ),
            (
                "MED-202602",
                owner_id,
                pet_map["Bella"],
                None,
                3,
                "Bella",
                "Dog",
                "3 years",
                "Mild Allergic Dermatitis (Seasonal Paw Itching)",
                "Full dermatological exam during home visit, soothing medicated oatmeal wash, prescribed 14-day antihistamine course.",
                "Bordetella (Kennel Cough Intranasal)",
                "2027-06-20",
                "Annual Bordetella & Heartworm Screen",
                "Dr. Sofia Morales",
                "ComfortCare Mobile Vets",
                "2026-10-18T14:15:00",
                staff_rec_id,
                now,
                now,
            ),
            (
                "MED-202603",
                owner_id,
                pet_map["Whiskers"],
                None,
                1,
                "Whiskers",
                "Cat",
                "5 years",
                "Upper Respiratory Congestion & Wellness Check",
                "Thoracic auscultation, hydration assessment, oral L-lysine supplement, and preventive FVRCP booster.",
                "FVRCP Core Vaccine, Feline Rabies",
                "2026-12-28",
                "Follow-up Wellness & FeLV Check",
                "Dr. Amina Okafor",
                "GreenPaws Veterinary Clinic",
                "2026-11-02T09:45:00",
                staff_rec_id,
                now,
                now,
            ),
        ]
        conn.executemany(
            """
            INSERT INTO medical_records (
                record_code, owner_id, pet_id, appointment_id, vet_id,
                pet_name, pet_species, pet_age_at_visit, ailment, intervention,
                vaccines_given, next_vaccine_date, next_vaccine_notes,
                doctor_name, clinic_name, visit_datetime, recorded_by_user_id,
                created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            sample_records,
        )

    conn.commit()


def init_db(app: Flask) -> None:
    """Initialize schema, apply migrations, and seed initial data."""
    with app.app_context():
        conn = get_db()
        conn.executescript(SCHEMA_SQL)
        _apply_migrations(conn)
        if app.config.get("AUTO_SEED", True):
            seed_database(conn)
        conn.commit()
