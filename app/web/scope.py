"""Project scope helpers for the ReagentVault web UI.

Role: the short checks that page routes use before reading or changing a
record: the active project, the access level, and whether a record belongs to
the active project.

Direction of control: routes call these helpers after loading a record; they
raise the HTTP error through Flask's abort and never touch the database.

Known guards: an out-of-scope record returns 404 rather than 403, so a page
does not reveal that a record exists in another project.

Known gaps: the checks cover the web UI. The JSON API is not scoped yet.
"""

from flask import abort, g, request

from ..services import LocationService, OligoService, ReagentService, SequenceStoreService

_location_service = LocationService()
_oligo_service = OligoService()
_reagent_service = ReagentService()
_sequence_store_service = SequenceStoreService()

# Sentinel for a route that carries no scoped record identifier.
_NO_RECORD = object()

# POST endpoints that only compute a preview. Every other POST on a scoped
# record is a write and needs WRITE or ADMIN access.
_READ_ONLY_POST_ENDPOINTS = {"web.assembly_run"}


def _resolve_owner_project(args: dict):
    """Resolve the project of every scoped record identifier in the path.

    :param args: the view arguments of the request.
    :return: _NO_RECORD when the route carries no scoped identifier, None when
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
        return _NO_RECORD
    if any(owner is None for owner in owners):
        return None
    if len(set(owners)) != 1:
        return None
    return owners[0]


def enforce_record_scope():
    """Keep every record route inside the active project.

    The check reads the record identifiers in the URL, so it covers detail,
    edit, nested and delete routes without repeating the check in each one.
    A record outside the active project returns 404, which does not reveal
    that it exists. A POST on a scoped record needs WRITE or ADMIN access,
    except for the documented preview endpoints.

    :return: None when the route is not scoped or access is granted.
    :failure: HTTP 404 for an out-of-scope or missing record, HTTP 403 for a
        write without WRITE access.
    """
    owner_project_id = _resolve_owner_project(request.view_args or {})
    if owner_project_id is _NO_RECORD:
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
