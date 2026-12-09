"""Web reagent browsing pages for ReagentVault.

Role: renders the read-only reagent list with its filters and the reagent
detail page, which gathers the reagent's chemicals, stored sequences, preps,
and oligo profile.

Direction of control: query parameters arrive here, the services return model
objects, and the templates render them.

Known gaps: there are no create, edit, or delete forms yet, and no pagination.
"""

from flask import abort, redirect, render_template, request, url_for

from ..services import LocationService, OligoService, ReagentService, SequenceStoreService
from . import web

reagent_service = ReagentService()
location_service = LocationService()
sequence_store_service = SequenceStoreService()
oligo_service = OligoService()


@web.get("/")
def index():
    """Send the root path to the reagent list.

    :return: a redirect to the reagent list.
    """
    return redirect(url_for("web.list_reagents"))


@web.get("/reagents")
def list_reagents():
    """Render the reagent list with its type and text filters.

    :return: the reagent list page; an empty table message when nothing
        matches the filters.
    """
    reagent_type_id = request.args.get("reagent_type_id", type=int)
    query = request.args.get("q", "")

    return render_template(
        "reagents/list.html",
        reagents=reagent_service.list_reagents(reagent_type_id=reagent_type_id, query=query or None),
        reagent_types=reagent_service.list_reagent_types(),
        selected_type=reagent_type_id,
        query=query,
    ), 200


@web.get("/reagents/<int:reagent_id>")
def reagent_detail(reagent_id: int):
    """Render the read-only detail page of one reagent.

    :return: the reagent detail page.
    :failure: HTTP 404 when the reagent does not exist.
    """
    reagent = reagent_service.get_reagent(reagent_id)
    if reagent is None:
        abort(404)

    return render_template(
        "reagents/detail.html",
        reagent=reagent,
        chemicals=reagent_service.list_chemicals(reagent_id=reagent_id),
        sequences=sequence_store_service.list_sequences(reagent_id),
        preps=location_service.list_preps(reagent_id=reagent_id),
        oligo=oligo_service.get_oligo(reagent_id),
    ), 200
