"""JSON API endpoints for ReagentVault stored sequences.

Role: exposes the sequence records owned by reagents, their CRUD operations,
and the computed properties endpoint of the JSON API.

Direction of control: request payloads are parsed here and validated by the
sequence store service; responses are JSON envelopes.

Known gaps: sequence features, assembly, export, and oligo endpoints are not
added yet.
"""

from flask import jsonify, request

from ..services import SequenceStoreService
from . import api

sequence_store_service = SequenceStoreService()


@api.get("/reagents/<int:reagent_id>/sequences")
def list_reagent_sequences(reagent_id: int):
    """List the sequences stored against a reagent.

    :return: JSON response with an ``items`` array; HTTP 404 when the reagent
        does not exist.
    """
    if sequence_store_service.get_reagent(reagent_id) is None:
        return jsonify(error=f"Reagent {reagent_id} not found."), 404

    items = sequence_store_service.list_sequences(reagent_id)
    return jsonify(items=[item.to_dict() for item in items]), 200


@api.post("/reagents/<int:reagent_id>/sequences")
def create_reagent_sequence(reagent_id: int):
    """Store a sequence against a reagent.

    :return: JSON response with the created sequence; HTTP 201 on success.
    :failure: HTTP 400 when the payload is invalid, HTTP 404 when the reagent
        is absent.
    """
    payload = request.get_json(silent=True) or {}
    try:
        record = sequence_store_service.create_sequence(
            reagent_id=reagent_id,
            sequence=payload.get("sequence"),
            sequence_type=payload.get("sequence_type"),
            role=payload.get("role"),
            frame=payload.get("frame"),
            start=payload.get("start"),
            end=payload.get("end"),
        )
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if record is None:
        return jsonify(error=f"Reagent {reagent_id} not found."), 404

    return jsonify(item=record.to_dict()), 201


@api.get("/sequences/<int:sequence_id>")
def get_sequence(sequence_id: int):
    """Fetch a stored sequence by identifier.

    :return: JSON response with the sequence; HTTP 404 when absent.
    """
    record = sequence_store_service.get_sequence(sequence_id)
    if record is None:
        return jsonify(error=f"Sequence {sequence_id} not found."), 404

    return jsonify(item=record.to_dict()), 200


@api.put("/sequences/<int:sequence_id>")
def update_sequence(sequence_id: int):
    """Apply a partial update to a stored sequence.

    :return: JSON response with the updated sequence; HTTP 200 on success.
    :failure: HTTP 400 when the update is invalid, HTTP 404 when absent.
    """
    payload = request.get_json(silent=True) or {}
    try:
        record = sequence_store_service.update_sequence(sequence_id, updates=payload)
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if record is None:
        return jsonify(error=f"Sequence {sequence_id} not found."), 404

    return jsonify(item=record.to_dict()), 200


@api.delete("/sequences/<int:sequence_id>")
def delete_sequence(sequence_id: int):
    """Delete a stored sequence.

    :return: empty response with HTTP 204 on success, HTTP 404 when absent.
    """
    deleted = sequence_store_service.delete_sequence(sequence_id)
    if not deleted:
        return jsonify(error=f"Sequence {sequence_id} not found."), 404

    return "", 204


@api.get("/sequences/<int:sequence_id>/properties")
def get_sequence_properties(sequence_id: int):
    """Compute the properties of a stored sequence.

    :return: JSON response with the sequence identifiers and its computed
        properties; HTTP 404 when absent.
    :failure: HTTP 400 when a calculation refuses the sequence, with the
        calculation's reason in the error message.
    """
    try:
        result = sequence_store_service.sequence_properties(sequence_id)
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if result is None:
        return jsonify(error=f"Sequence {sequence_id} not found."), 404

    return jsonify(item=result), 200
