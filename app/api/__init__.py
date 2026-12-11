"""JSON API blueprint for ReagentVault.

Role: groups the JSON API endpoints behind a single Flask blueprint so that
future endpoint modules register onto a shared prefix. It also owns the record
scope guard shared by every API route.

Direction of control: blueprints receive requests after the application
factory has registered them; the guard runs after the application
authentication hook.

Known gaps: ORF listing, vector map drawing, and reagent typing endpoints are
not added yet. Reagent types are global taxonomy and are not project scoped.
"""

from functools import wraps

from flask import Blueprint, abort, g, request

from ..scoping import NO_RECORD, resolve_record_project

api = Blueprint("api", __name__, url_prefix="/api")


@api.before_request
def check_record_scope():
    """Keep every API record route inside the active project.

    The check reads the record identifiers in the URL, so it covers detail,
    nested, update, and delete routes. A record outside the active project
    returns 404, which does not reveal that it exists. A write needs WRITE or
    ADMIN access. The application authentication hook runs first, so an
    unauthenticated request still gets its 401.

    :return: None when the route is not scoped or access is granted.
    :failure: HTTP 404 for an out-of-scope or missing record, HTTP 403 for a
        write without WRITE access.
    """
    owner_project_id = resolve_record_project(request.view_args or {})
    if owner_project_id is NO_RECORD:
        return None

    project = g.get("current_project")
    if project is None or owner_project_id != project.id:
        abort(404)

    if request.method in ("POST", "PUT", "DELETE"):
        if g.get("current_access") not in ("WRITE", "ADMIN"):
            abort(403)
    return None


def api_project():
    """Return the active project of an API data route.

    :return: the Project stored on ``flask.g``.
    :failure: HTTP 403 when no project is active for the signed-in user.
    """
    project = g.get("current_project")
    if project is None:
        abort(403)
    return project


def admin_required(view):
    """Allow the route only to global administrators.

    :param view: route function to wrap.
    :return: the wrapped function.
    :failure: HTTP 401 without a session user, HTTP 403 without the ADMIN role.
    """

    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("current_user") is None:
            abort(401)
        if g.get("current_role") != "ADMIN":
            abort(403)
        return view(*args, **kwargs)

    return wrapped


def api_write_project():
    """Return the active project when the user may write in it.

    Creation routes have no record identifier in the URL, so the record scope
    guard does not check their access; they use this instead.

    :return: the Project stored on ``flask.g``.
    :failure: HTTP 403 when no project is active or the access level is READ.
    """
    project = api_project()
    if g.get("current_access") not in ("WRITE", "ADMIN"):
        abort(403)
    return project


from . import auth, chemicals, locations, oligos, projects, reagent_types, reagents, sequences  # noqa: E402,F401
from . import health  # noqa: E402,F401
