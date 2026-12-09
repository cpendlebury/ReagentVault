"""Web reagent pages for ReagentVault.

Role: renders the reagent list with its filters, the reagent detail page, and
the create and edit forms. The detail page gathers the reagent's chemicals,
stored sequences, preps, and oligo profile.

Direction of control: query and form values arrive here, the services validate
them, and the templates render the result. Successful writes redirect so a
browser refresh does not resubmit the form.

Known gaps: no pagination, and the sequence, oligo, and location records are
shown read-only on the detail page.
"""

import json

from flask import abort, flash, redirect, render_template, request, url_for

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


def _form_values() -> dict:
    """Read the reagent form fields from the request.

    :return: dictionary with the scalar fields and the raw properties text.
    """
    return {
        "name": request.form.get("name", ""),
        "reagent_type_id": request.form.get("reagent_type_id", ""),
        "status": request.form.get("status", ""),
        "description": request.form.get("description", ""),
        "source": request.form.get("source", ""),
        "restrictions": request.form.get("restrictions", ""),
        "properties": request.form.get("properties", ""),
    }


def _reagent_type_id(raw):
    """Parse the optional reagent type select value.

    :param raw: form value, empty for no type.
    :return: the integer identifier, or None.
    :failure: raises ValueError when the value is not an integer, which can
        only happen with a hand-made request because the form uses a select.
    """
    if not raw:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError) as error:
        raise ValueError("Reagent type must be chosen from the list.") from error


def _parse_properties(raw):
    """Parse the properties textarea as a JSON object.

    :param raw: textarea text, empty for no properties.
    :return: the parsed dictionary, or None when empty.
    :failure: raises ValueError when the text is not valid JSON or not an
        object.
    """
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError as error:
        raise ValueError(f"Properties must be valid JSON: {error.msg}.") from error
    if not isinstance(value, dict):
        raise ValueError("Properties must be a JSON object.")
    return value


def _render_form(reagent=None, form=None, error=None):
    """Render the reagent form for creation or editing.

    :param reagent: existing reagent on an edit page, None on creation.
    :param form: field values to fill the inputs with.
    :param error: validation message to show, or None.
    :return: the rendered template response with HTTP 200.
    """
    return render_template(
        "reagents/form.html",
        reagent=reagent,
        reagent_types=reagent_service.list_reagent_types(),
        form=form or {},
        error=error,
    ), 200


@web.get("/reagents/new")
def new_reagent():
    """Render the create form for a reagent.

    :return: the empty form page.
    """
    return _render_form(form={"status": "ACTIVE"})


@web.post("/reagents")
def create_reagent():
    """Create a reagent from the submitted form.

    :return: a redirect to the new reagent on success, or the form with the
        error.
    """
    form = _form_values()
    try:
        reagent = reagent_service.create_reagent(
            name=form["name"],
            reagent_type_id=_reagent_type_id(form["reagent_type_id"]),
            status=form["status"] or "ACTIVE",
            description=form["description"] or None,
            source=form["source"] or None,
            restrictions=form["restrictions"] or None,
            properties=_parse_properties(form["properties"]),
        )
    except ValueError as error:
        return _render_form(form=form, error=str(error))

    flash(f"Created reagent '{reagent.name}'.")
    return redirect(url_for("web.reagent_detail", reagent_id=reagent.id))


@web.get("/reagents/<int:reagent_id>/edit")
def edit_reagent(reagent_id: int):
    """Render the edit form of one reagent.

    :return: the filled form page.
    :failure: HTTP 404 when the reagent does not exist.
    """
    reagent = reagent_service.get_reagent(reagent_id)
    if reagent is None:
        abort(404)

    form = {
        "name": reagent.name,
        "reagent_type_id": reagent.reagent_type_id or "",
        "status": reagent.status,
        "description": reagent.description or "",
        "source": reagent.source or "",
        "restrictions": reagent.restrictions or "",
        "properties": json.dumps(reagent.properties_json, indent=2) if reagent.properties_json else "",
    }
    return _render_form(reagent=reagent, form=form)


@web.post("/reagents/<int:reagent_id>")
def update_reagent(reagent_id: int):
    """Apply the edit form of one reagent.

    :return: a redirect to the reagent on success, or the form with the error.
    :failure: HTTP 404 when the reagent does not exist.
    """
    reagent = reagent_service.get_reagent(reagent_id)
    if reagent is None:
        abort(404)

    form = _form_values()
    try:
        updated = reagent_service.update_reagent(
            reagent_id,
            updates={
                "name": form["name"],
                "reagent_type_id": _reagent_type_id(form["reagent_type_id"]),
                "status": form["status"] or "ACTIVE",
                "description": form["description"] or None,
                "source": form["source"] or None,
                "restrictions": form["restrictions"] or None,
                "properties": _parse_properties(form["properties"]),
            },
        )
    except ValueError as error:
        return _render_form(reagent=reagent, form=form, error=str(error))

    if updated is None:
        abort(404)

    flash(f"Updated reagent '{updated.name}'.")
    return redirect(url_for("web.reagent_detail", reagent_id=updated.id))


@web.post("/reagents/<int:reagent_id>/delete")
def delete_reagent(reagent_id: int):
    """Delete a reagent and its owned records.

    :return: a redirect to the reagent list.
    :failure: HTTP 404 when the reagent does not exist.
    """
    if not reagent_service.delete_reagent(reagent_id):
        abort(404)

    flash("Reagent deleted.")
    return redirect(url_for("web.list_reagents"))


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
