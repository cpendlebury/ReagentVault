"""JSON API endpoints for ReagentVault reagents and chemical records.

Role: exposes the reagent CRUD operations plus the nested chemical safety
records of the JSON API.

Direction of control: request payloads are parsed here and validated by the
reagent service; responses are JSON envelopes.

Known gaps: no pagination is applied; the reagent list supports type and free
text filters only.
"""

from flask import jsonify, request

from ..services import ReagentService
from . import api, api_project, api_write_project

reagent_service = ReagentService()


@api.get("/reagents")
def list_reagents():
    """List reagents, optionally filtered by type or free text.

    :return: JSON response with an ``items`` array; empty array when nothing
        matches the supplied filters.
    """
    reagent_type_id = request.args.get("reagent_type_id", type=int)
    query = request.args.get("q")
    project = api_project()

    items = reagent_service.list_reagents(
        reagent_type_id=reagent_type_id,
        query=query,
        project_id=project.id,
    )
    return jsonify(items=[item.to_dict() for item in items]), 200


@api.post("/reagents")
def create_reagent():
    """Create a reagent.

    :return: JSON response with the created reagent; HTTP 201 on success.
    :failure: HTTP 400 when the supplied payload is invalid.
    """
    payload = request.get_json(silent=True) or {}
    project = api_write_project()
    try:
        reagent = reagent_service.create_reagent(
            project_id=project.id,
            name=payload.get("name"),
            reagent_type_id=payload.get("reagent_type_id"),
            status=payload.get("status") or "ACTIVE",
            description=payload.get("description"),
            source=payload.get("source"),
            restrictions=payload.get("restrictions"),
            properties=payload.get("properties"),
        )
    except ValueError as error:
        return jsonify(error=str(error)), 400

    return jsonify(item=reagent.to_dict()), 201


@api.get("/reagents/<int:reagent_id>")
def get_reagent(reagent_id: int):
    """Fetch a single reagent by identifier.

    :return: JSON response with the reagent; HTTP 404 when absent.
    """
    reagent = reagent_service.get_reagent(reagent_id)
    if reagent is None:
        return jsonify(error=f"Reagent {reagent_id} not found."), 404

    return jsonify(item=reagent.to_dict()), 200


@api.put("/reagents/<int:reagent_id>")
def update_reagent(reagent_id: int):
    """Apply a partial update to a reagent.

    :return: JSON response with the updated reagent; HTTP 200 on success.
    :failure: HTTP 400 when the update is invalid, HTTP 404 when absent.
    """
    payload = request.get_json(silent=True) or {}
    try:
        updated = reagent_service.update_reagent(reagent_id, updates=payload)
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if updated is None:
        return jsonify(error=f"Reagent {reagent_id} not found."), 404

    return jsonify(item=updated.to_dict()), 200


@api.delete("/reagents/<int:reagent_id>")
def delete_reagent(reagent_id: int):
    """Delete a reagent and its associated chemical records.

    :return: empty response with HTTP 204 on success, HTTP 404 when absent.
    """
    deleted = reagent_service.delete_reagent(reagent_id)
    if not deleted:
        return jsonify(error=f"Reagent {reagent_id} not found."), 404

    return "", 204


# ---------------------------------------------------------------------
# Chemical records nested under reagents
# ---------------------------------------------------------------------


@api.get("/reagents/<int:reagent_id>/chemicals")
def list_chemicals_for_reagent(reagent_id: int):
    """List chemical records for a single reagent.

    :return: JSON response with an ``items`` array; empty array when the
        reagent has no chemicals.
    """
    items = reagent_service.list_chemicals(reagent_id=reagent_id)
    return jsonify(items=[item.to_dict() for item in items]), 200


@api.post("/reagents/<int:reagent_id>/chemicals")
def create_chemical_for_reagent(reagent_id: int):
    """Create a chemical safety record for a reagent.

    :return: JSON response with the created chemical; HTTP 201 on success.
    :failure: HTTP 400 when the payload is invalid, HTTP 404 when the owning
        reagent is absent.
    """
    payload = request.get_json(silent=True) or {}
    try:
        chemical = reagent_service.create_chemical(
            reagent_id=reagent_id,
            name=payload.get("name"),
            cas_number=payload.get("cas_number"),
            msds_url=payload.get("msds_url"),
            hazard_class=payload.get("hazard_class"),
            notes=payload.get("notes"),
        )
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if chemical is None:
        return jsonify(error=f"Reagent {reagent_id} not found."), 404

    return jsonify(item=chemical.to_dict()), 201


@api.delete("/reagents/<int:reagent_id>/chemicals/<int:chemical_id>")
def delete_chemical_for_reagent(reagent_id: int, chemical_id: int):
    """Delete a chemical safety record belonging to a reagent.

    :return: empty response with HTTP 204 on success, HTTP 404 when absent.
    """
    chemical = reagent_service.get_chemical(chemical_id)
    if chemical is None or chemical.reagent_id != reagent_id:
        return jsonify(error=f"Chemical {chemical_id} not found on reagent {reagent_id}."), 404

    reagent_service.delete_chemical(chemical_id)
    return "", 204
