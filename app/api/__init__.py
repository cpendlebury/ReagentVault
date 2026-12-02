"""JSON API blueprint for ReagentVault.

Role: groups the JSON API endpoints behind a single Flask blueprint so that
future endpoint modules register onto a shared prefix.

Direction of control: blueprints receive requests after the application
factory has registered them.

Known gaps: only the health endpoint module exists under this package so far.
"""

from flask import Blueprint

api = Blueprint("api", __name__, url_prefix="/api")

from . import health  # noqa: E402,F401  # registers the /api/health endpoint onto `api`
