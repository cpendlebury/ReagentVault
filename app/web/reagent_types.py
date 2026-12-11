"""Web reagent type pages for ReagentVault.

Role: renders the reagent type list and the create and edit forms, and applies
the form submissions through ReagentService.

Direction of control: form values arrive here, the service validates them, and
the templates render the result. Successful writes redirect to the list.

Known gaps: no pagination, and a type that is still referenced by a reagent can
only be refused, not reassigned from this page.
"""

from flask import abort, flash, redirect, render_template, request, url_for

from ..services import ReagentService
from . import admin_required, web

reagent_service = ReagentService()


def _form_values() -> dict:
    """Read the reagent type form fields from the request.

    :return: dictionary with name, description, and status as submitted.
    """
    return {
        "name": request.form.get("name", ""),
        "description": request.form.get("description", ""),
        "status": request.form.get("status", ""),
    }


@web.get("/reagent-types")
def list_reagent_types():
    """Render the reagent type list.

    :return: the list page; an empty message when no types exist.
    """
    return render_template("reagent_types/list.html", reagent_types=reagent_service.list_reagent_types()), 200


@web.get("/reagent-types/new")
@admin_required
def new_reagent_type():
    """Render the create form for a reagent type.

    :return: the empty form page.
    """
    return render_template(
        "reagent_types/form.html",
        reagent_type=None,
        form={"status": "ACTIVE"},
        error=None,
    ), 200


@web.post("/reagent-types")
@admin_required
def create_reagent_type():
    """Create a reagent type from the submitted form.

    :return: a redirect to the list on success, or the form with the error.
    """
    form = _form_values()
    try:
        reagent_type = reagent_service.create_reagent_type(
            name=form["name"],
            description=form["description"] or None,
            status=form["status"] or "ACTIVE",
        )
    except ValueError as error:
        return render_template("reagent_types/form.html", reagent_type=None, form=form, error=str(error)), 200

    flash(f"Created reagent type '{reagent_type.name}'.")
    return redirect(url_for("web.list_reagent_types"))


@web.get("/reagent-types/<int:reagent_type_id>/edit")
@admin_required
def edit_reagent_type(reagent_type_id: int):
    """Render the edit form of one reagent type.

    :return: the filled form page.
    :failure: HTTP 404 when the type does not exist.
    """
    reagent_type = reagent_service.get_reagent_type(reagent_type_id)
    if reagent_type is None:
        abort(404)

    form = {
        "name": reagent_type.name,
        "description": reagent_type.description or "",
        "status": reagent_type.status,
    }
    return render_template("reagent_types/form.html", reagent_type=reagent_type, form=form, error=None), 200


@web.post("/reagent-types/<int:reagent_type_id>")
@admin_required
def update_reagent_type(reagent_type_id: int):
    """Apply the edit form of one reagent type.

    :return: a redirect to the list on success, or the form with the error.
    :failure: HTTP 404 when the type does not exist.
    """
    reagent_type = reagent_service.get_reagent_type(reagent_type_id)
    if reagent_type is None:
        abort(404)

    form = _form_values()
    try:
        reagent_service.update_reagent_type(
            reagent_type_id,
            updates={
                "name": form["name"],
                "description": form["description"] or None,
                "status": form["status"] or "ACTIVE",
            },
        )
    except ValueError as error:
        return render_template("reagent_types/form.html", reagent_type=reagent_type, form=form, error=str(error)), 200

    flash(f"Updated reagent type '{form['name']}'.")
    return redirect(url_for("web.list_reagent_types"))


@web.post("/reagent-types/<int:reagent_type_id>/delete")
@admin_required
def delete_reagent_type(reagent_type_id: int):
    """Delete a reagent type, refusing when a reagent still uses it.

    :return: a redirect to the list with a flash message.
    :failure: HTTP 404 when the type does not exist.
    """
    try:
        deleted = reagent_service.delete_reagent_type(reagent_type_id)
    except ValueError as error:
        flash(str(error))
        return redirect(url_for("web.list_reagent_types"))

    if not deleted:
        abort(404)

    flash("Reagent type deleted.")
    return redirect(url_for("web.list_reagent_types"))
