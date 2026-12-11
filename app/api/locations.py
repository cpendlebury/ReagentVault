"""JSON API endpoints for ReagentVault reagent storage locations.

Role: exposes the container, well, and prep CRUD operations of the JSON API.

Direction of control: request payloads are parsed here and validated by the
location service; responses are JSON envelopes.

Known gaps: no pagination is applied; the endpoint set covers the MVP location
operations only.
"""

from flask import jsonify, request

from ..services import LocationService
from . import api, api_project, api_write_project

location_service = LocationService()


# ---------------------------------------------------------------------
# Container endpoints
# ---------------------------------------------------------------------


@api.get("/containers")
def list_containers():
    """List all reagent storage containers.

    :return: JSON response with an ``items`` array; empty array when none exist.
    """
    project = api_project()
    items = location_service.list_containers(project_id=project.id)
    return jsonify(items=[item.to_dict() for item in items]), 200


@api.post("/containers")
def create_container():
    """Create a reagent storage container.

    :return: JSON response with the created container; HTTP 201 on success.
    :failure: HTTP 400 when the supplied payload is invalid.
    """
    payload = request.get_json(silent=True) or {}
    project = api_write_project()
    try:
        container = location_service.create_container(
            project_id=project.id,
            container_type=payload.get("type"),
            size=payload.get("size"),
            rows=payload.get("rows"),
            cols=payload.get("cols"),
            num_wells=payload.get("num_wells"),
            name=payload.get("name"),
            description=payload.get("description"),
            status=payload.get("status") or "ACTIVE",
            properties=payload.get("properties"),
        )
    except ValueError as error:
        return jsonify(error=str(error)), 400

    return jsonify(item=container.to_dict()), 201


@api.get("/containers/<int:container_id>")
def get_container(container_id: int):
    """Fetch a single container by identifier.

    :return: JSON response with the container; HTTP 404 when absent.
    """
    container = location_service.get_container(container_id)
    if container is None:
        return jsonify(error=f"Container {container_id} not found."), 404

    return jsonify(item=container.to_dict()), 200


@api.put("/containers/<int:container_id>")
def update_container(container_id: int):
    """Apply a partial update to a container.

    :return: JSON response with the updated container; HTTP 200 on success.
    :failure: HTTP 400 when the update is invalid, HTTP 404 when absent.
    """
    payload = request.get_json(silent=True) or {}
    try:
        updated = location_service.update_container(container_id, updates=payload)
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if updated is None:
        return jsonify(error=f"Container {container_id} not found."), 404

    return jsonify(item=updated.to_dict()), 200


@api.delete("/containers/<int:container_id>")
def delete_container(container_id: int):
    """Delete a container that no longer holds wells.

    :return: empty response with HTTP 204 on success, HTTP 404 when absent.
    :failure: HTTP 400 when the container still holds wells.
    """
    try:
        deleted = location_service.delete_container(container_id)
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if not deleted:
        return jsonify(error=f"Container {container_id} not found."), 404

    return "", 204


# ---------------------------------------------------------------------
# Well endpoints nested under containers
# ---------------------------------------------------------------------


@api.get("/containers/<int:container_id>/wells")
def list_wells(container_id: int):
    """List wells that belong to a container.

    :return: JSON response with an ``items`` array; empty array when the
        container has no wells.
    """
    items = location_service.list_wells(container_id=container_id)
    return jsonify(items=[item.to_dict() for item in items]), 200


@api.post("/containers/<int:container_id>/wells")
def create_well(container_id: int):
    """Create a well within a container.

    :return: JSON response with the created well; HTTP 201 on success.
    :failure: HTTP 400 when the supplied coordinates are invalid or a well
        already exists at those coordinates, HTTP 404 when the container is
        absent.
    """
    payload = request.get_json(silent=True) or {}
    try:
        well = location_service.create_well(
            container_id=container_id,
            row_num=payload.get("row_num"),
            col=payload.get("col"),
        )
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if well is None:
        return jsonify(error=f"Container {container_id} not found."), 404

    return jsonify(item=well.to_dict()), 201


@api.delete("/containers/<int:container_id>/wells/<int:well_id>")
def delete_well(container_id: int, well_id: int):
    """Delete a well that belongs to a container.

    :return: empty response with HTTP 204 on success, HTTP 404 when absent.
    """
    well = location_service.get_well(well_id)
    if well is None or well.container_id != container_id:
        return jsonify(error=f"Well {well_id} not found in container {container_id}."), 404

    location_service.delete_well(well_id)
    return "", 204


# ---------------------------------------------------------------------
# Prep endpoints
# ---------------------------------------------------------------------


@api.get("/preps")
def list_preps():
    """List prep records, optionally filtered by reagent or well.

    :return: JSON response with an ``items`` array; empty array when nothing
        matches the supplied filters.
    """
    reagent_id = request.args.get("reagent_id", type=int)
    well_id = request.args.get("well_id", type=int)
    project = api_project()

    items = location_service.list_preps(reagent_id=reagent_id, well_id=well_id, project_id=project.id)
    return jsonify(items=[item.to_dict() for item in items]), 200


def _check_prep_references(project_id: int, reagent_id, well_id) -> None:
    """Check that a prep's reagent and well are in the active project.

    :param project_id: active project identifier.
    :param reagent_id: optional reagent identifier from the payload.
    :param well_id: optional well identifier from the payload.
    :failure: raises ValueError when a reference is malformed, absent, or in
        another project.
    """
    if reagent_id is not None:
        if isinstance(reagent_id, bool) or not isinstance(reagent_id, int):
            raise ValueError("Reagent id must be an integer.")
        reagent = location_service.get_reagent(reagent_id)
        if reagent is None:
            raise ValueError(f"Reagent {reagent_id} does not exist.")
        if reagent.project_id != project_id:
            raise ValueError(f"Reagent {reagent_id} is outside the active project.")

    if well_id is not None:
        if isinstance(well_id, bool) or not isinstance(well_id, int):
            raise ValueError("Well id must be an integer.")
        well = location_service.get_well(well_id)
        if well is None:
            raise ValueError(f"Well {well_id} does not exist.")
        if well.container.project_id != project_id:
            raise ValueError(f"Well {well_id} is outside the active project.")


@api.post("/preps")
def create_prep():
    """Create a preparation record.

    :return: JSON response with the created prep; HTTP 201 on success.
    :failure: HTTP 400 when the supplied payload is invalid, HTTP 404 when a
        referenced reagent or well is absent.
    """
    payload = request.get_json(silent=True) or {}
    project = api_write_project()
    try:
        _check_prep_references(project.id, payload.get("reagent_id"), payload.get("well_id"))
        prep = location_service.create_prep(
            project_id=project.id,
            name=payload.get("name"),
            reagent_id=payload.get("reagent_id"),
            well_id=payload.get("well_id"),
            status=payload.get("status") or "ACTIVE",
            properties=payload.get("properties"),
        )
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if prep is None:
        return jsonify(error=f"Referenced reagent or well not found."), 404

    return jsonify(item=prep.to_dict()), 201


@api.get("/preps/<int:prep_id>")
def get_prep(prep_id: int):
    """Fetch a single prep record by identifier.

    :return: JSON response with the prep; HTTP 404 when absent.
    """
    prep = location_service.get_prep(prep_id)
    if prep is None:
        return jsonify(error=f"Prep {prep_id} not found."), 404

    return jsonify(item=prep.to_dict()), 200


@api.put("/preps/<int:prep_id>")
def update_prep(prep_id: int):
    """Apply a partial update to a prep record.

    :return: JSON response with the updated prep; HTTP 200 on success.
    :failure: HTTP 400 when the update is invalid, HTTP 404 when absent.
    """
    payload = request.get_json(silent=True) or {}
    project = api_project()
    try:
        # The service does not check references on update (defect A6), and a
        # reference from another project would escape scoping.
        if "reagent_id" in payload or "well_id" in payload:
            _check_prep_references(project.id, payload.get("reagent_id"), payload.get("well_id"))
        updated = location_service.update_prep(prep_id, updates=payload)
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if updated is None:
        return jsonify(error=f"Prep {prep_id} not found."), 404

    return jsonify(item=updated.to_dict()), 200


@api.delete("/preps/<int:prep_id>")
def delete_prep(prep_id: int):
    """Delete a prep record.

    :return: empty response with HTTP 204 on success, HTTP 404 when absent.
    """
    deleted = location_service.delete_prep(prep_id)
    if not deleted:
        return jsonify(error=f"Prep {prep_id} not found."), 404

    return "", 204
