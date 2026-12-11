"""JSON API endpoints for ReagentVault chemical safety records.

Role: exposes the standalone chemical lookup endpoints of the JSON API.

Direction of control: request payloads are parsed here and validated by the
reagent service; responses are JSON envelopes.

Known gaps: no link from chemicals back to full reagent context beyond the
owner identifier; pagination is not applied.
"""

from flask import jsonify, request

from ..services import ReagentService
from . import api, api_project, api_write_project

reagent_service = ReagentService()


@api.get("/chemicals")
def list_chemicals():
    """List chemical records, optionally filtered by owner reagent.

    :return: JSON response with an ``items`` array; empty array when nothing
        matches the supplied filter.
    """
    reagent_id = request.args.get("reagent_id", type=int)
    project = api_project()
    items = reagent_service.list_chemicals(reagent_id=reagent_id, project_id=project.id)
    return jsonify(items=[item.to_dict() for item in items]), 200


@api.post("/chemicals")
def create_chemical():
    """Create a chemical safety record.

    :return: JSON response with the created chemical; HTTP 201 on success.
    :failure: HTTP 400 when the payload is invalid, HTTP 404 when the owning
        reagent is absent.
    """
    payload = request.get_json(silent=True) or {}
    project = api_write_project()
    reagent_id = payload.get("reagent_id")
    reagent = reagent_service.get_reagent(reagent_id) if isinstance(reagent_id, int) else None
    if reagent is None or reagent.project_id != project.id:
        return jsonify(error=f"Reagent {reagent_id} not found."), 404

    try:
        chemical = reagent_service.create_chemical(
            reagent_id=reagent.id,
            name=payload.get("name"),
            cas_number=payload.get("cas_number"),
            msds_url=payload.get("msds_url"),
            hazard_class=payload.get("hazard_class"),
            notes=payload.get("notes"),
        )
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if chemical is None:
        return jsonify(error=f"Reagent {payload.get('reagent_id')} not found."), 404

    return jsonify(item=chemical.to_dict()), 201


@api.get("/chemicals/<int:chemical_id>")
def get_chemical(chemical_id: int):
    """Fetch a single chemical record by identifier.

    :return: JSON response with the chemical; HTTP 404 when absent.
    """
    chemical = reagent_service.get_chemical(chemical_id)
    if chemical is None:
        return jsonify(error=f"Chemical {chemical_id} not found."), 404

    return jsonify(item=chemical.to_dict()), 200


@api.delete("/chemicals/<int:chemical_id>")
def delete_chemical(chemical_id: int):
    """Delete a chemical safety record.

    :return: empty response with HTTP 204 on success, HTTP 404 when absent.
    """
    deleted = reagent_service.delete_chemical(chemical_id)
    if not deleted:
        return jsonify(error=f"Chemical {chemical_id} not found."), 404

    return "", 204
