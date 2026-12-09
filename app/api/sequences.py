"""JSON API endpoints for ReagentVault stored sequences and features.

Role: exposes the sequence records owned by reagents, their CRUD operations,
the computed properties endpoint, and the features annotated on a sequence.

Direction of control: request payloads are parsed here and validated by the
sequence store service; responses are JSON envelopes.

Known gaps: export and oligo endpoints are not added yet. The assembly
endpoint previews a construction and does not persist the result.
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


# ---------------------------------------------------------------------
# Features annotated on a sequence
# ---------------------------------------------------------------------


@api.get("/sequences/<int:sequence_id>/features")
def list_sequence_features(sequence_id: int):
    """List the features of a stored sequence.

    :return: JSON response with an ``items`` array; HTTP 404 when the sequence
        does not exist.
    """
    if sequence_store_service.get_sequence(sequence_id) is None:
        return jsonify(error=f"Sequence {sequence_id} not found."), 404

    items = sequence_store_service.list_features(sequence_id)
    return jsonify(items=[item.to_dict() for item in items]), 200


@api.post("/sequences/<int:sequence_id>/features")
def create_sequence_feature(sequence_id: int):
    """Annotate a stored sequence with a feature.

    :return: JSON response with the created feature; HTTP 201 on success.
    :failure: HTTP 400 when the payload is invalid, HTTP 404 when the sequence
        is absent.
    """
    payload = request.get_json(silent=True) or {}
    try:
        record = sequence_store_service.create_feature(
            sequence_id=sequence_id,
            feature_type=payload.get("type"),
            feature_name=payload.get("name"),
            start=payload.get("start"),
            end=payload.get("end"),
            direction=payload.get("direction"),
            descriptor_type=payload.get("descriptor_type"),
            descriptor_name=payload.get("descriptor_name"),
        )
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if record is None:
        return jsonify(error=f"Sequence {sequence_id} not found."), 404

    return jsonify(item=record.to_dict()), 201


@api.get("/features/<int:feature_id>")
def get_feature(feature_id: int):
    """Fetch a sequence feature by identifier.

    :return: JSON response with the feature; HTTP 404 when absent.
    """
    record = sequence_store_service.get_feature(feature_id)
    if record is None:
        return jsonify(error=f"Feature {feature_id} not found."), 404

    return jsonify(item=record.to_dict()), 200


@api.put("/features/<int:feature_id>")
def update_feature(feature_id: int):
    """Apply a partial update to a sequence feature.

    :return: JSON response with the updated feature; HTTP 200 on success.
    :failure: HTTP 400 when the update is invalid, HTTP 404 when absent.
    """
    payload = request.get_json(silent=True) or {}
    # The API names the fields type and name; the model calls them
    # feature_type and feature_name. Map them here so a partial update keeps
    # the same vocabulary as create.
    updates = {}
    if "type" in payload:
        updates["feature_type"] = payload["type"]
    if "name" in payload:
        updates["feature_name"] = payload["name"]
    for key in ("start", "end", "direction", "descriptor_type", "descriptor_name"):
        if key in payload:
            updates[key] = payload[key]

    try:
        record = sequence_store_service.update_feature(feature_id, updates=updates)
    except ValueError as error:
        return jsonify(error=str(error)), 400

    if record is None:
        return jsonify(error=f"Feature {feature_id} not found."), 404

    return jsonify(item=record.to_dict()), 200


@api.delete("/features/<int:feature_id>")
def delete_feature(feature_id: int):
    """Delete a sequence feature.

    :return: empty response with HTTP 204 on success, HTTP 404 when absent.
    """
    deleted = sequence_store_service.delete_feature(feature_id)
    if not deleted:
        return jsonify(error=f"Feature {feature_id} not found."), 404

    return "", 204


# ---------------------------------------------------------------------
# Vector assembly preview
# ---------------------------------------------------------------------


@api.get("/reagents/<int:reagent_id>/assembly-inputs")
def get_assembly_inputs(reagent_id: int):
    """Report the stored assembly inputs of a vector.

    :return: JSON response with the DNA sequence, the 5' and 3' cloning site
        names, and the 5' and 3' linker sequences; HTTP 404 when the reagent is
        absent.
    :failure: HTTP 400 when the reagent has no DNA sequence or a site or
        linker feature type occurs more than once.
    """
    if sequence_store_service.get_reagent(reagent_id) is None:
        return jsonify(error=f"Reagent {reagent_id} not found."), 404

    try:
        inputs = sequence_store_service.assembly_inputs(reagent_id)
    except ValueError as error:
        return jsonify(error=str(error)), 400

    return jsonify(item=inputs), 200


@api.post("/reagents/<int:reagent_id>/assembly")
def assemble_vector(reagent_id: int):
    """Assemble a vector from stored sequences without persisting the result.

    :return: JSON response with the strategy, parent and insert identifiers,
        the assembled sequence, and its length; HTTP 200 on success.
    :failure: HTTP 400 when the request or the stored inputs are invalid,
        HTTP 404 when the vector reagent is absent.
    """
    if sequence_store_service.get_reagent(reagent_id) is None:
        return jsonify(error=f"Reagent {reagent_id} not found."), 404

    payload = request.get_json(silent=True) or {}
    try:
        result = sequence_store_service.assemble_vector(
            vector_id=reagent_id,
            insert_id=payload.get("insert_id"),
            strategy=payload.get("strategy"),
            five_prime_site=payload.get("five_prime_site"),
            three_prime_site=payload.get("three_prime_site"),
            five_prime_linker=payload.get("five_prime_linker"),
            three_prime_linker=payload.get("three_prime_linker"),
            reverse_insert=payload.get("reverse_insert", False),
        )
    except ValueError as error:
        return jsonify(error=str(error)), 400

    return jsonify(item=result), 200
