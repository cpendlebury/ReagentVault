"""Shared project-scope resolution for the JSON API and the web UI.

Role: maps the record identifiers in a request's view arguments to the
project that owns them, so both surfaces enforce the same rule.

Direction of control: the API and web ``before_request`` guards call
:func:`resolve_record_project`; it reads records through the services and
returns a decision, leaving HTTP error handling to the callers.

Known gaps: only identifiers in the URL are resolved here. Identifiers in a
JSON or form body (for example a prep's reagent id) are checked by the route
that accepts them.
"""

from .services import LocationService, OligoService, ReagentService, SequenceStoreService

_location_service = LocationService()
_oligo_service = OligoService()
_reagent_service = ReagentService()
_sequence_store_service = SequenceStoreService()

# Returned when the route carries no scoped record identifier. It is distinct
# from None, which means that a named record is missing.
NO_RECORD = object()


def resolve_record_project(args: dict):
    """Resolve the project of every scoped record identifier in the path.

    :param args: the view arguments of the request.
    :return: NO_RECORD when the route carries no scoped identifier, None when
        a record is absent or the identifiers disagree, otherwise the shared
        project identifier.
    """
    owners = []

    if "reagent_id" in args:
        reagent = _reagent_service.get_reagent(args["reagent_id"])
        owners.append(reagent.project_id if reagent is not None else None)
    if "container_id" in args:
        container = _location_service.get_container(args["container_id"])
        owners.append(container.project_id if container is not None else None)
    if "prep_id" in args:
        prep = _location_service.get_prep(args["prep_id"])
        owners.append(prep.project_id if prep is not None else None)
    if "well_id" in args:
        well = _location_service.get_well(args["well_id"])
        container = _location_service.get_container(well.container_id) if well is not None else None
        owners.append(container.project_id if container is not None else None)
    if "sequence_id" in args:
        sequence = _sequence_store_service.get_sequence(args["sequence_id"])
        owners.append(sequence.reagent.project_id if sequence is not None else None)
    if "feature_id" in args:
        feature = _sequence_store_service.get_feature(args["feature_id"])
        owners.append(feature.sequence.reagent.project_id if feature is not None else None)
    if "chemical_id" in args:
        chemical = _reagent_service.get_chemical(args["chemical_id"])
        owners.append(chemical.reagent.project_id if chemical is not None else None)
    if "oligo_id" in args:
        oligo = _oligo_service.get_oligo_by_id(args["oligo_id"])
        owners.append(oligo.reagent.project_id if oligo is not None else None)

    if not owners:
        return NO_RECORD
    if any(owner is None for owner in owners):
        return None
    if len(set(owners)) != 1:
        return None
    return owners[0]
