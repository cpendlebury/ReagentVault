"""JSON API endpoints for project selection.

Role: lists the projects the signed-in user can read and switches the active
project of the session, which scopes every other API call.

Direction of control: the session user comes from the application
authentication hook; the access service decides readability.

Known gaps: projects are not created or edited here; that is the web UI.
"""

from flask import abort, g, jsonify, request, session

from ..services import AccessService
from . import api

access_service = AccessService()


def _api_user():
    """Return the signed-in user or raise HTTP 401.

    :return: the User stored on ``flask.g``.
    :failure: HTTP 401 when the session points at no existing user.
    """
    user = g.get("current_user")
    if user is None:
        abort(401)
    return user


@api.get("/projects")
def list_projects():
    """List the projects the signed-in user can read.

    :return: JSON response with an ``items`` array; each item carries the
        project fields, the lab name, and the user's access level.
    """
    user = _api_user()
    items = []
    for project in access_service.readable_projects(user.id):
        item = project.to_dict()
        item["lab_name"] = project.lab.name
        item["access_level"] = access_service.access_level(user.id, project.id)
        items.append(item)
    return jsonify(items=items), 200


@api.post("/projects/select")
def select_project():
    """Switch the active project of the session.

    Body: ``{"project_id": N}``.

    :return: JSON confirmation with the selected project id; HTTP 200.
    :failure: HTTP 400 when the id is not an integer, HTTP 404 when the
        project is absent or unreadable.
    """
    user = _api_user()
    payload = request.get_json(silent=True) or {}
    project_id = payload.get("project_id")
    if isinstance(project_id, bool) or not isinstance(project_id, int):
        return jsonify(error="project_id must be an integer."), 400

    project = access_service.get_project(project_id)
    if project is None or not access_service.can_read(user.id, project.id):
        return jsonify(error=f"Project {project_id} not found."), 404

    session["project_id"] = project.id
    return jsonify(status="ok", project_id=project.id), 200
