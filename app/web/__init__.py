"""ReagentVault web UI blueprint.

Role: serves the server-rendered HTML interface at the root path. Pages are
Jinja templates styled with Pico.css; interactions are progressively enhanced
with HTMX and Alpine.js. The JSON API stays the external surface for scripts.

Direction of control: the application factory registers this blueprint; a
before_request guard sends unauthenticated page requests to the login page,
and the route modules render templates from the services.

Known gaps: the shell, login, browsing, the forms for reagents, reagent types,
chemicals, containers, wells, preps, sequences, and sequence features, the restriction,
assembly, reading frame, and vector map views, the oligo pages, and the
ADMIN-gated user administration exist. The list pages paginate. There is no
project or lab scoping.
"""

from functools import wraps

from flask import Blueprint, abort, current_app, g, redirect, request, session, url_for

web = Blueprint("web", __name__)

# Endpoints reachable without a session: the login form and its submission.
_LOGIN_ENDPOINTS = ("web.login", "web.login_submit")


def project_optional(view):
    """Mark a view as reachable without an active project.

    The marker is read from the registered view function by the project guard,
    so an exemption is explicit at the route instead of inferred from its name.

    :param view: route function to mark.
    :return: the same function, with the marker attribute set.
    """
    view.project_optional = True
    return view


def admin_required(view):
    """Allow the route only to global administrators.

    :param view: route function to wrap.
    :return: the wrapped function.
    :failure: redirects to the login page without a session, and raises HTTP
        403 for a signed-in user without the ADMIN role.
    """

    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("user_id") is None:
            return redirect(url_for("web.login"))
        if g.get("current_role") != "ADMIN":
            abort(403)
        return view(*args, **kwargs)

    return wrapped


@web.before_request
def require_login():
    """Redirect unauthenticated page requests to the login page.

    :return: None when the request may proceed, a redirect to the login page
        when no user is in the session.
    """
    if request.endpoint in _LOGIN_ENDPOINTS:
        return None
    if session.get("user_id") is None:
        # Keep the query string so filters survive the login round trip.
        target = request.full_path if request.query_string else request.path
        return redirect(url_for("web.login", next=target))
    return None


@web.before_request
def require_project():
    """Send a signed-in user without any project access to the project page.

    Project, lab, user, and login pages stay reachable without an active
    project; every record page needs one.

    :return: None when the request may proceed, a redirect otherwise.
    """
    if session.get("user_id") is None:
        return None
    if g.get("current_project") is not None:
        return None

    view = current_app.view_functions.get(request.endpoint or "")
    if getattr(view, "project_optional", False):
        return None
    return redirect(url_for("web.list_projects"))


@web.before_request
def check_record_scope():
    """Apply the project scope to every record route.

    :return: None when the route is not scoped or access is granted.
    :failure: HTTP 404 or 403 from the scope helper.
    """
    from .scope import enforce_record_scope

    return enforce_record_scope()


from . import auth, locations, oligos, projects, reagent_types, reagents, sequences, users  # noqa: E402,F401
