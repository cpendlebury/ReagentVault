"""JSON API endpoints for ReagentVault oligo profiles.

Role: exposes the oligo profile of a reagent, the protocol-filtered profile
list, the sequencing primer map text, and the drawn oligo map. The oligo DNA
is managed through the sequence endpoints.

Direction of control: request payloads are parsed here and validated by the
oligo service; responses are JSON envelopes, except the oligo map, which is a
PDF document.

Known gaps: no route manages oligo modifications, and the map has no golden
image check.
"""

from flask import Response, jsonify, request

from ..services import OligoService
from . import api, api_project

oligo_service = OligoService()


@api.get("/oligos")
def list_oligos():
    """List oligo profiles, optionally filtered by protocol.

    :return: JSON response with an ``items`` array; empty when none match.
    """
    protocol = request.args.get("protocol")
    project = api_project()
    items = oligo_service.list_oligos(protocol=protocol, project_id=project.id)
    return jsonify(items=[item.to_dict() for item in items]), 200


@api.get("/oligos/<int:oligo_id>")
def get_oligo(oligo_id: int):
    """Fetch an oligo profile by identifier.

    :return: JSON response with the profile; HTTP 404 when absent.
    """
    profile = oligo_service.get_oligo_by_id(oligo_id)
    if profile is None:
        return jsonify(error=f"Oligo {oligo_id} not found."), 404

    return jsonify(item=profile.to_dict()), 200


@api.get("/reagents/<int:reagent_id>/oligo")
def get_reagent_oligo(reagent_id: int):
    """Fetch the oligo profile of a reagent.

    :return: JSON response with the profile; HTTP 404 when the reagent has
        none.
    """
    profile = oligo_service.get_oligo(reagent_id)
    if profile is None:
        return jsonify(error=f"Reagent {reagent_id} has no oligo profile."), 404

    return jsonify(item=profile.to_dict()), 200


@api.post("/reagents/<int:reagent_id>/oligo")
def create_reagent_oligo(reagent_id: int):
    """Create the oligo profile of a reagent, optionally storing its DNA.

    :return: JSON response with the created profile; HTTP 201 on success.
    :failure: HTTP 400 when the payload is invalid or a profile or code
        already exists, HTTP 404 when the reagent is absent.
    """
    payload = request.get_json(silent=True) or {}
    try:
        profile = oligo_service.create_oligo(
            reagent_id=reagent_id,
            sequence=payload.get("sequence"),
            code=payload.get("code"),
            protocol=payload.get("protocol") or "",
            oligo_type=payload.get("oligo_type"),
        )
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if profile is None:
        return jsonify(error=f"Reagent {reagent_id} not found."), 404

    return jsonify(item=profile.to_dict()), 201


@api.put("/oligos/<int:oligo_id>")
def update_oligo(oligo_id: int):
    """Apply a partial update to an oligo profile.

    :return: JSON response with the updated profile; HTTP 200 on success.
    :failure: HTTP 400 when the update is invalid, HTTP 404 when absent.
    """
    payload = request.get_json(silent=True) or {}
    try:
        profile = oligo_service.update_oligo(oligo_id, updates=payload)
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if profile is None:
        return jsonify(error=f"Oligo {oligo_id} not found."), 404

    return jsonify(item=profile.to_dict()), 200


@api.delete("/oligos/<int:oligo_id>")
def delete_oligo(oligo_id: int):
    """Delete an oligo profile. The reagent and its sequence stay.

    :return: empty response with HTTP 204 on success, HTTP 404 when absent.
    """
    deleted = oligo_service.delete_oligo(oligo_id)
    if not deleted:
        return jsonify(error=f"Oligo {oligo_id} not found."), 404

    return "", 204


@api.get("/reagents/<int:reagent_id>/sequencing-primers")
def get_sequencing_primers(reagent_id: int):
    """Return the sequencing primer map text of a stored vector.

    :return: JSON response with the map text under ``content``; HTTP 404 when
        the reagent is absent.
    :failure: HTTP 400 when the reagent has no DNA sequence.
    """
    try:
        content = oligo_service.sequencing_primer_map(reagent_id)
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if content is None:
        return jsonify(error=f"Reagent {reagent_id} not found."), 404

    return jsonify(item={"content": content}), 200


@api.get("/reagents/<int:reagent_id>/oligo-map")
def get_oligo_map(reagent_id: int):
    """Draw the oligo map of a stored vector as a PDF document.

    :return: PDF response; HTTP 404 when the reagent is absent.
    :failure: HTTP 400 when the reagent has no DNA sequence.
    """
    try:
        pdf = oligo_service.oligo_map_pdf(reagent_id)
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if pdf is None:
        return jsonify(error=f"Reagent {reagent_id} not found."), 404

    return Response(pdf, mimetype="application/pdf")
