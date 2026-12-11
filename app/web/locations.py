"""Web location pages for ReagentVault.

Role: renders and applies the container, well, and prep forms of the HTML
interface.

Direction of control: form values arrive here, the location service validates
them, and the templates render the result. Successful writes redirect to a
detail or list page.

Known guards: the routes parse numbers and check parent ownership before the
call, so browser input cannot reach the known API defects A2 (nested delete
ignores the parent), A3 (non-integer values raise TypeError), A5 (container
well count), or A6 (prep update references). The API itself is unchanged.

Known gaps: no pagination and no prep filters in the UI.
"""

import json

from flask import abort, flash, redirect, render_template, request, url_for

from ..services import LocationService, ReagentService
from . import web
from .forms import parse_int, parse_properties
from .pagination import pagination_for

location_service = LocationService()
reagent_service = ReagentService()


def _required_int(raw, field_name: str) -> int:
    """Parse a required whole number form field.

    :param raw: raw form value.
    :param field_name: label used in the error message.
    :return: the integer, at least one.
    :failure: raises ValueError when the field is empty, not a number, or
        below one.
    """
    value = parse_int(raw, field_name, 1)
    if value is None:
        raise ValueError(f"{field_name} is required.")
    return value


# ---------------------------------------------------------------------
# Containers
# ---------------------------------------------------------------------


def _container_form_values() -> dict:
    """Read the container form fields from the request.

    :return: dictionary with the scalar fields and the raw properties text.
    """
    return {
        "type": request.form.get("type", ""),
        "size": request.form.get("size", ""),
        "rows": request.form.get("rows", ""),
        "cols": request.form.get("cols", ""),
        "num_wells": request.form.get("num_wells", ""),
        "name": request.form.get("name", ""),
        "description": request.form.get("description", ""),
        "status": request.form.get("status", ""),
        "properties": request.form.get("properties", ""),
    }


def _render_container_form(container=None, form=None, error=None):
    """Render the container form for creation or editing.

    :param container: existing container on an edit page, None on creation.
    :param form: field values to fill the inputs with.
    :param error: validation message to show, or None.
    :return: the rendered template response with HTTP 200.
    """
    return render_template("containers/form.html", container=container, form=form or {}, error=error), 200


@web.get("/containers")
def list_containers():
    """Render the container list.

    :return: the list page.
    """
    pagination = pagination_for(location_service.count_containers())
    return render_template(
        "containers/list.html",
        containers=location_service.list_containers(limit=pagination["per_page"], offset=pagination["offset"]),
        pagination=pagination,
    ), 200


@web.get("/containers/new")
def new_container():
    """Render the create form for a container.

    :return: the empty form page.
    """
    return _render_container_form(form={"status": "ACTIVE"})


@web.post("/containers")
def create_container():
    """Create a container from the submitted form.

    :return: a redirect to the new container, or the form with the error.
    """
    form = _container_form_values()
    try:
        container = location_service.create_container(
            container_type=form["type"],
            size=form["size"] or None,
            rows=parse_int(form["rows"], "Rows", 1),
            cols=parse_int(form["cols"], "Cols", 1),
            num_wells=parse_int(form["num_wells"], "Number of wells", 1),
            name=form["name"] or None,
            description=form["description"] or None,
            status=form["status"] or "ACTIVE",
            properties=parse_properties(form["properties"]),
        )
    except ValueError as error:
        return _render_container_form(form=form, error=str(error))

    flash(f"Created container '{container.name or container.id}'.")
    return redirect(url_for("web.container_detail", container_id=container.id))


@web.get("/containers/<int:container_id>")
def container_detail(container_id: int):
    """Render the detail page of one container with its wells.

    :return: the detail page.
    :failure: HTTP 404 when the container does not exist.
    """
    container = location_service.get_container(container_id)
    if container is None:
        abort(404)

    return render_template(
        "containers/detail.html",
        container=container,
        wells=location_service.list_wells(container_id=container_id),
    ), 200


@web.get("/containers/<int:container_id>/edit")
def edit_container(container_id: int):
    """Render the edit form of one container.

    :return: the filled form page.
    :failure: HTTP 404 when the container does not exist.
    """
    container = location_service.get_container(container_id)
    if container is None:
        abort(404)

    form = {
        "type": container.type,
        "size": container.size or "",
        "rows": container.rows if container.rows is not None else "",
        "cols": container.cols if container.cols is not None else "",
        "num_wells": container.num_wells if container.num_wells is not None else "",
        "name": container.name or "",
        "description": container.description or "",
        "status": container.status,
        "properties": "",
    }
    if container.properties_json:
        form["properties"] = json.dumps(container.properties_json, indent=2)
    return _render_container_form(container=container, form=form)


@web.post("/containers/<int:container_id>")
def update_container(container_id: int):
    """Apply the edit form of one container.

    :return: a redirect to the container on success, or the form with the
        error.
    :failure: HTTP 404 when the container does not exist.
    """
    container = location_service.get_container(container_id)
    if container is None:
        abort(404)

    form = _container_form_values()
    try:
        updated = location_service.update_container(
            container_id,
            updates={
                "type": form["type"],
                "size": form["size"] or None,
                "rows": parse_int(form["rows"], "Rows", 1),
                "cols": parse_int(form["cols"], "Cols", 1),
                "num_wells": parse_int(form["num_wells"], "Number of wells", 1),
                "name": form["name"] or None,
                "description": form["description"] or None,
                "status": form["status"] or "ACTIVE",
                "properties": parse_properties(form["properties"]),
            },
        )
    except ValueError as error:
        return _render_container_form(container=container, form=form, error=str(error))

    if updated is None:
        abort(404)
    flash(f"Updated container '{updated.name or updated.id}'.")
    return redirect(url_for("web.container_detail", container_id=updated.id))


@web.post("/containers/<int:container_id>/delete")
def delete_container(container_id: int):
    """Delete a container that no longer holds wells.

    :return: a redirect to the list, with a flash message when wells remain.
    :failure: HTTP 404 when the container does not exist.
    """
    try:
        deleted = location_service.delete_container(container_id)
    except ValueError as error:
        flash(str(error))
        return redirect(url_for("web.container_detail", container_id=container_id))

    if not deleted:
        abort(404)

    flash("Container deleted.")
    return redirect(url_for("web.list_containers"))


# ---------------------------------------------------------------------
# Wells
# ---------------------------------------------------------------------


@web.post("/containers/<int:container_id>/wells")
def create_well(container_id: int):
    """Add a well to a container.

    :return: a redirect back to the container.
    :failure: HTTP 404 when the container does not exist; a flash message when
        the coordinates are invalid or already used.
    """
    if location_service.get_container(container_id) is None:
        abort(404)

    try:
        well = location_service.create_well(
            container_id,
            _required_int(request.form.get("row_num"), "Row"),
            _required_int(request.form.get("col"), "Column"),
        )
    except ValueError as error:
        flash(str(error))
        return redirect(url_for("web.container_detail", container_id=container_id))

    if well is None:
        abort(404)
    flash(f"Added well {well.row_char}{well.col}.")
    return redirect(url_for("web.container_detail", container_id=container_id))


@web.post("/containers/<int:container_id>/wells/<int:well_id>/delete")
def delete_well(container_id: int, well_id: int):
    """Delete a well of a container.

    The well must belong to the container in the path, so this route does not
    repeat defect A2.

    :return: a redirect back to the container.
    :failure: HTTP 404 when the container or the well does not exist, or the
        well belongs to another container.
    """
    if location_service.get_container(container_id) is None:
        abort(404)
    well = location_service.get_well(well_id)
    if well is None or well.container_id != container_id:
        abort(404)

    location_service.delete_well(well_id)
    flash("Well deleted.")
    return redirect(url_for("web.container_detail", container_id=container_id))


# ---------------------------------------------------------------------
# Preps
# ---------------------------------------------------------------------


def _prep_form_values() -> dict:
    """Read the prep form fields from the request.

    :return: dictionary with the scalar fields and the raw properties text.
    """
    return {
        "name": request.form.get("name", ""),
        "reagent_id": request.form.get("reagent_id", ""),
        "well_id": request.form.get("well_id", ""),
        "status": request.form.get("status", ""),
        "properties": request.form.get("properties", ""),
    }


def _render_prep_form(prep=None, form=None, error=None):
    """Render the prep form for creation or editing.

    :param prep: existing prep on an edit page, None on creation.
    :param form: field values to fill the inputs with.
    :param error: validation message to show, or None.
    :return: the rendered template response with HTTP 200.
    """
    containers = location_service.list_containers()
    return render_template(
        "preps/form.html",
        prep=prep,
        reagents=reagent_service.list_reagents(),
        wells_by_container=[(container, location_service.list_wells(container_id=container.id)) for container in containers],
        form=form or {},
        error=error,
    ), 200


@web.get("/preps")
def list_preps():
    """Render the prep list.

    :return: the list page, with reagent names and container-qualified well
        labels resolved for display.
    """
    well_labels = {}
    for container in location_service.list_containers():
        for well in location_service.list_wells(container_id=container.id):
            well_labels[well.id] = f"{container.name or container.id} / {well.row_char}{well.col}"

    pagination = pagination_for(location_service.count_preps())
    return render_template(
        "preps/list.html",
        preps=location_service.list_preps(limit=pagination["per_page"], offset=pagination["offset"]),
        reagents={reagent.id: reagent.name for reagent in reagent_service.list_reagents()},
        wells=well_labels,
        pagination=pagination,
    ), 200


@web.get("/preps/new")
def new_prep():
    """Render the create form for a prep.

    :return: the empty form page.
    """
    return _render_prep_form(form={"status": "ACTIVE"})


@web.post("/preps")
def create_prep():
    """Create a prep from the submitted form.

    :return: a redirect to the list, or the form with the error.
    """
    form = _prep_form_values()
    try:
        prep = location_service.create_prep(
            name=form["name"],
            reagent_id=parse_int(form["reagent_id"], "Reagent"),
            well_id=parse_int(form["well_id"], "Well"),
            status=form["status"] or "ACTIVE",
            properties=parse_properties(form["properties"]),
        )
    except ValueError as error:
        return _render_prep_form(form=form, error=str(error))

    if prep is None:
        return _render_prep_form(form=form, error="Referenced reagent or well not found.")

    flash(f"Created prep '{prep.name}'.")
    return redirect(url_for("web.list_preps"))


@web.get("/preps/<int:prep_id>/edit")
def edit_prep(prep_id: int):
    """Render the edit form of one prep.

    :return: the filled form page.
    :failure: HTTP 404 when the prep does not exist.
    """
    prep = location_service.get_prep(prep_id)
    if prep is None:
        abort(404)

    form = {
        "name": prep.name,
        "reagent_id": prep.reagent_id or "",
        "well_id": prep.well_id or "",
        "status": prep.status,
        "properties": json.dumps(prep.properties_json, indent=2) if prep.properties_json else "",
    }
    return _render_prep_form(prep=prep, form=form)


@web.post("/preps/<int:prep_id>")
def update_prep(prep_id: int):
    """Apply the edit form of one prep.

    :return: a redirect to the list on success, or the form with the error.
    :failure: HTTP 404 when the prep does not exist.
    """
    prep = location_service.get_prep(prep_id)
    if prep is None:
        abort(404)

    form = _prep_form_values()
    try:
        reagent_id = parse_int(form["reagent_id"], "Reagent")
        well_id = parse_int(form["well_id"], "Well")
        # The service does not check references on update (defect A6), so the
        # form route does it before writing.
        if reagent_id is not None and location_service.get_reagent(reagent_id) is None:
            raise ValueError(f"Reagent {reagent_id} does not exist.")
        if well_id is not None and location_service.get_well(well_id) is None:
            raise ValueError(f"Well {well_id} does not exist.")

        updated = location_service.update_prep(
            prep_id,
            updates={
                "name": form["name"],
                "reagent_id": reagent_id,
                "well_id": well_id,
                "status": form["status"] or "ACTIVE",
                "properties": parse_properties(form["properties"]),
            },
        )
    except ValueError as error:
        return _render_prep_form(prep=prep, form=form, error=str(error))

    if updated is None:
        abort(404)
    flash(f"Updated prep '{updated.name}'.")
    return redirect(url_for("web.list_preps"))


@web.post("/preps/<int:prep_id>/delete")
def delete_prep(prep_id: int):
    """Delete a prep.

    :return: a redirect to the list.
    :failure: HTTP 404 when the prep does not exist.
    """
    if not location_service.delete_prep(prep_id):
        abort(404)

    flash("Prep deleted.")
    return redirect(url_for("web.list_preps"))
