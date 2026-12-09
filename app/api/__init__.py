"""JSON API blueprint for ReagentVault.

Role: groups the JSON API endpoints behind a single Flask blueprint so that
future endpoint modules register onto a shared prefix.

Direction of control: blueprints receive requests after the application
factory has registered them.

Known gaps: the reagent, location, chemical, authentication, and stored
sequence domains are exposed; feature, assembly, export, and oligo endpoints
are not added yet.
"""

from flask import Blueprint

api = Blueprint("api", __name__, url_prefix="/api")

from . import auth, chemicals, locations, reagent_types, reagents, sequences  # noqa: E402,F401
from . import health  # noqa: E402,F401
