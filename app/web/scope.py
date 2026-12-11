"""Project scope helpers for the ReagentVault web UI.

Role: the short checks that page routes and the web guard use: the active
project, the access level, and whether a record belongs to the active project.
Record ownership is resolved by the shared :mod:`app.scoping` module.

Direction of control: routes call these helpers after loading a record; they
raise the HTTP error through Flask's abort and never touch the database.

Known guards: an out-of-scope record returns 404 rather than 403, so a page
does not reveal that a record exists in another project.

Known gaps: the checks cover the web UI; the JSON API has its own guard over
the same resolver.
"""

from flask import abort, g, request

from ..scoping import NO_RECORD, resolve_record_project

# POST endpoints that only compute a preview. Every other POST on a scoped
# record is a write and needs WRITE or ADMIN access.
_READ_ONLY_POST_ENDPOINTS = {"web.assembly_run"}


def enforce_record_scope():
    """Keep every web record route inside the active project.

    The check reads the record identifiers in the URL, so it covers detail,
    edit, nested and delete routes without repeating the check in each one.
    A record outside the active project returns 404, which does not reveal
    that it exists. A POST on a scoped record needs WRITE or ADMIN access,
    except for the documented preview endpoints.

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

    if request.method == "POST" and request.endpoint not in _READ_ONLY_POST_ENDPOINTS:
        if g.get("current_access") not in ("WRITE", "ADMIN"):
            abort(403)
    return None


def current_project():
    """Return the active project of the request.

    :return: the Project stored on ``flask.g``.
    :failure: HTTP 404 when no project is active, for example for a user with
        no membership.
    """
    project = g.get("current_project")
    if project is None:
        abort(404)
    return project


def require_write():
    """Require WRITE or ADMIN access in the active project.

    :return: None when the user may write.
    :failure: HTTP 403 for a READ-only user.
    """
    if g.get("current_access") not in ("WRITE", "ADMIN"):
        abort(403)
