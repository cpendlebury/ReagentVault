"""JSON API endpoints for ReagentVault reagent types.

Role: exposes the reagent type CRUD operations of the JSON API under the
``/api/reagent-types`` prefix.

Direction of control: request payloads are parsed here and validated by the
reagent service; responses are JSON envelopes.

Known gaps: no pagination is applied; the endpoint set is intentionally small
until the broader API surface is designed.
"""

from flask import jsonify, request

from ..services import ReagentService
from . import admin_required, api

reagent_service = ReagentService()


@api.get("/reagent-types")
def list_reagent_types():
    """List all reagent types.

    :return: JSON response with an ``items`` array; empty array when none exist.
    """
    items = reagent_service.list_reagent_types()
    return jsonify(items=[item.to_dict() for item in items]), 200


@api.post("/reagent-types")
@admin_required
def create_reagent_type():
    """Create a reagent type.

    :return: JSON response with the created reagent type; HTTP 201 on success.
    :failure: HTTP 400 when the supplied payload is invalid, HTTP 403 without
        the global ADMIN role.
    """
    payload = request.get_json(silent=True) or {}
    try:
        reagent_type = reagent_service.create_reagent_type(
            name=payload.get("name"),
            description=payload.get("description"),
            status=payload.get("status") or "ACTIVE",
        )
    except ValueError as error:
        return jsonify(error=str(error)), 400

    return jsonify(item=reagent_type.to_dict()), 201


@api.get("/reagent-types/<int:reagent_type_id>")
def get_reagent_type(reagent_type_id: int):
    """Fetch a single reagent type by identifier.

    :return: JSON response with the reagent type; HTTP 404 when absent.
    """
    reagent_type = reagent_service.get_reagent_type(reagent_type_id)
    if reagent_type is None:
        return jsonify(error=f"Reagent type {reagent_type_id} not found."), 404

    return jsonify(item=reagent_type.to_dict()), 200


@api.put("/reagent-types/<int:reagent_type_id>")
@admin_required
def update_reagent_type(reagent_type_id: int):
    """Apply a partial update to a reagent type.

    :return: JSON response with the updated reagent type; HTTP 200 on success.
    :failure: HTTP 400 when the update is invalid, HTTP 403 without the global
        ADMIN role, HTTP 404 when absent.
    """
    payload = request.get_json(silent=True) or {}
    try:
        updated = reagent_service.update_reagent_type(reagent_type_id, updates=payload)
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if updated is None:
        return jsonify(error=f"Reagent type {reagent_type_id} not found."), 404

    return jsonify(item=updated.to_dict()), 200


@api.delete("/reagent-types/<int:reagent_type_id>")
@admin_required
def delete_reagent_type(reagent_type_id: int):
    """Delete a reagent type that has no reagents assigned.

    :return: empty response with HTTP 204 on success, HTTP 404 when absent.
    :failure: HTTP 400 when the type is still referenced by a reagent, HTTP
        403 without the global ADMIN role.
    """
    try:
        deleted = reagent_service.delete_reagent_type(reagent_type_id)
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if not deleted:
        return jsonify(error=f"Reagent type {reagent_type_id} not found."), 404

    return "", 204
