"""Educational Resources endpoints (/api/resources)."""

from __future__ import annotations

import sqlite3

from flask import Blueprint, jsonify, request

from backend.auth_utils import get_current_user, login_required
from backend.database import get_db, row_to_dict, utc_now_iso
from backend.validators import clean_str, get_payload, slugify

resources_bp = Blueprint("resources", __name__, url_prefix="/api/resources")


@resources_bp.get("")
def list_resources():
    """List and search educational pet health articles and guides."""
    db = get_db()
    clauses: list[str] = []
    params: list = []

    category = clean_str(request.args.get("category"), 80)
    if category:
        clauses.append("LOWER(category) = LOWER(?)")
        params.append(category)

    species = clean_str(request.args.get("species"), 80)
    if species:
        clauses.append("LOWER(species) LIKE LOWER(?)")
        params.append(f"%{species}%")

    q = clean_str(request.args.get("q"), 120)
    if q:
        like = f"%{q}%"
        clauses.append("(title LIKE ? OR summary LIKE ? OR content LIKE ? OR category LIKE ?)")
        params.extend([like, like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = db.execute(
        f"""
        SELECT id, slug, title, category, species, summary, author_name,
               read_time_minutes, published_at
        FROM educational_resources
        {where_sql}
        ORDER BY published_at DESC, id DESC
        """,
        params,
    ).fetchall()

    return jsonify({"count": len(rows), "resources": [dict(r) for r in rows]}), 200


@resources_bp.get("/<resource_key>")
def get_resource(resource_key: str):
    """Retrieve a single educational article by numeric ID or URL slug."""
    db = get_db()
    if resource_key.isdigit():
        row = db.execute(
            "SELECT * FROM educational_resources WHERE id = ?",
            (int(resource_key),),
        ).fetchone()
    else:
        row = db.execute(
            "SELECT * FROM educational_resources WHERE slug = ?",
            (resource_key.lower(),),
        ).fetchone()

    if not row:
        return jsonify({"error": "Educational resource not found."}), 404
    return jsonify({"resource": dict(row)}), 200


@resources_bp.post("")
@login_required(roles=("vet", "admin"))
def create_resource():
    """Publish a new educational article or pet care guide (vet/admin only)."""
    user = get_current_user()
    data = get_payload()

    title = clean_str(data.get("title"), 200)
    category = clean_str(data.get("category"), 80)
    species = clean_str(data.get("species"), 80) or "All Pets"
    summary = clean_str(data.get("summary"), 500)
    content = clean_str(data.get("content"), 20000)
    author_name = clean_str(data.get("author_name"), 120) or user["name"]
    slug = slugify(clean_str(data.get("slug"), 160) or title)

    errors: list[str] = []
    if len(title) < 4:
        errors.append("title must be at least 4 characters.")
    if not category:
        errors.append("category is required.")
    if len(summary) < 10:
        errors.append("summary must be at least 10 characters.")
    if len(content) < 20:
        errors.append("content must be at least 20 characters.")

    try:
        read_time_minutes = int(data.get("read_time_minutes", max(1, len(content.split()) // 180 or 2)))
        if read_time_minutes < 1:
            errors.append("read_time_minutes must be at least 1.")
    except (TypeError, ValueError):
        read_time_minutes = 5
        errors.append("read_time_minutes must be an integer.")

    if errors:
        return jsonify({"error": "Validation failed", "details": errors}), 400

    db = get_db()
    now = utc_now_iso()
    try:
        cursor = db.execute(
            """
            INSERT INTO educational_resources (
                slug, title, category, species, summary, content,
                author_name, read_time_minutes, published_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (slug, title, category, species, summary, content, author_name, read_time_minutes, now),
        )
        db.commit()
    except sqlite3.IntegrityError:
        return jsonify({"error": f"A resource with slug '{slug}' already exists."}), 409

    resource = row_to_dict(
        db.execute("SELECT * FROM educational_resources WHERE id = ?", (cursor.lastrowid,)).fetchone()
    )
    return jsonify({"message": "Educational resource published.", "resource": resource}), 201
