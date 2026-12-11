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

from flask import Blueprint, g, redirect, request, session, url_for

web = Blueprint("web", __name__)

# Endpoints reachable without a session: the login form and its submission.
_LOGIN_ENDPOINTS = ("web.login", "web.login_submit")


@web.before_request
def require_login():
    """Redirect unauthenticated page requests to the login page.

    :return: None when the request may proceed, a redirect to the login page
        when no user is in the session.
    """
    if request.endpoint in _LOGIN_ENDPOINTS:
        return None
    if session.get("user_id") is None:
        return redirect(url_for("web.login"))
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

    endpoint = request.endpoint or ""
    if any(part in endpoint for part in ("project", "lab", "user", "login", "logout")):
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
