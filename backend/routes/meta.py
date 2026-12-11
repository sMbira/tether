"""Platform health and services catalog metadata endpoints (/api/health, /api/services)."""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from backend.database import get_db
from backend.pet_breeds import PET_BREEDS, SPECIES_LIST

meta_bp = Blueprint("meta", __name__, url_prefix="/api")


@meta_bp.get("/breeds")
def list_breeds():
    """Return all recognized breeds grouped by pet species (or filtered by ?species=Dog)."""
    species_param = (request.args.get("species") or "").strip()
    if species_param:
        matched = next(
            (key for key in PET_BREEDS if key.lower() == species_param.lower()),
            None,
        )
        if not matched:
            return jsonify({"error": f"Unknown species '{species_param}'.", "species": SPECIES_LIST}), 404
        return jsonify({"species": matched, "count": len(PET_BREEDS[matched]), "breeds": PET_BREEDS[matched]}), 200

    return jsonify({"species": SPECIES_LIST, "breeds": PET_BREEDS}), 200


@meta_bp.get("/health")
def health():
    """Health check verifying API availability and database connectivity."""
    db = get_db()
    db.execute("SELECT 1").fetchone()
    return jsonify({"status": "ok", "service": "tether-backend"}), 200


@meta_bp.get("/services")
def list_services():
    """Return Tether's 6 core services enriched with live database counts."""
    db = get_db()
    vet_count = db.execute("SELECT COUNT(*) AS c FROM vets WHERE is_available = 1").fetchone()["c"]
    telemed_count = db.execute(
        "SELECT COUNT(*) AS c FROM vets WHERE offers_telemedicine = 1 AND is_available = 1"
    ).fetchone()["c"]
    home_visit_count = db.execute(
        "SELECT COUNT(*) AS c FROM vets WHERE offers_home_visits = 1 AND is_available = 1"
    ).fetchone()["c"]
    emergency_count = db.execute(
        "SELECT COUNT(*) AS c FROM vets WHERE offers_emergency = 1 AND is_available = 1"
    ).fetchone()["c"]
    resource_count = db.execute("SELECT COUNT(*) AS c FROM educational_resources").fetchone()["c"]

    services = [
        {
            "slug": "appointment-scheduling",
            "name": "Appointment Scheduling",
            "description": "Book vet appointments online with ease and convenience.",
            "endpoint": "/api/appointments",
            "available_vets": vet_count,
        },
        {
            "slug": "veterinary-directory",
            "name": "Veterinary Directory",
            "description": "Find trusted veterinarians in your area with reviews and ratings.",
            "endpoint": "/api/vets",
            "available_vets": vet_count,
        },
        {
            "slug": "telemedicine-consultations",
            "name": "Telemedicine Consultations",
            "description": "Get virtual vet advice from home for non-emergency issues.",
            "endpoint": "/api/appointments?service_type=telemedicine",
            "available_vets": telemed_count,
        },
        {
            "slug": "home-visits",
            "name": "Home Visits",
            "description": "Arrange for vets to visit your home for pet check-ups.",
            "endpoint": "/api/appointments?service_type=home_visit",
            "available_vets": home_visit_count,
        },
        {
            "slug": "educational-resources",
            "name": "Educational Resources",
            "description": "Access articles, guides, and tips on pet health and wellness.",
            "endpoint": "/api/resources",
            "article_count": resource_count,
        },
        {
            "slug": "emergency-support",
            "name": "Emergency Support",
            "description": "24/7 emergency assistance for urgent pet health concerns.",
            "endpoint": "/api/emergencies",
            "emergency_clinics": emergency_count,
        },
    ]
    return jsonify({"services": services}), 200
