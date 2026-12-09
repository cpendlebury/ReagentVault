"""JSON API blueprint for ReagentVault.

Role: groups the JSON API endpoints behind a single Flask blueprint so that
future endpoint modules register onto a shared prefix.

Direction of control: blueprints receive requests after the application
factory has registered them.

Known gaps: the reagent, location, chemical, authentication, stored sequence,
feature, assembly, export, and oligo profile domains are exposed; ORF listing,
vector map drawing, and reagent typing endpoints are not added yet.
"""

from flask import Blueprint

api = Blueprint("api", __name__, url_prefix="/api")

from . import auth, chemicals, locations, oligos, reagent_types, reagents, sequences  # noqa: E402,F401
from . import health  # noqa: E402,F401
