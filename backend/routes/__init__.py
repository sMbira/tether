"""REST API route blueprints for Tether."""

from backend.routes.appointments import appointments_bp
from backend.routes.auth import auth_bp
from backend.routes.contact import contact_bp
from backend.routes.dashboard import dashboard_bp
from backend.routes.emergencies import emergencies_bp
from backend.routes.meta import meta_bp
from backend.routes.pets import pets_bp
from backend.routes.records import records_bp
from backend.routes.resources import resources_bp
from backend.routes.vets import vets_bp

ALL_BLUEPRINTS = (
    meta_bp,
    auth_bp,
    pets_bp,
    vets_bp,
    appointments_bp,
    resources_bp,
    emergencies_bp,
    contact_bp,
    dashboard_bp,
    records_bp,
)
