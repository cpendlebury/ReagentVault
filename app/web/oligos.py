"""Web oligo pages for ReagentVault.

Role: renders the oligo profile list and forms, the sequencing primer map, and
the oligo map PDF.

Direction of control: form values arrive here, OligoService validates them,
and the templates render the result. Successful writes redirect.

Known gaps: the oligo DNA is edited on the sequence pages, not here; there is
no map golden-image check.
"""

from flask import Response, abort, flash, redirect, render_template, request, url_for

from ..services import OligoService
from . import web
from .pagination import pagination_for
from .scope import current_project

oligo_service = OligoService()


def _form_values() -> dict:
    """Read the oligo form fields from the request.

    :return: dictionary with the profile fields and the optional sequence.
    """
    return {
        "sequence": request.form.get("sequence", ""),
        "code": request.form.get("code", ""),
        "protocol": request.form.get("protocol", ""),
        "oligo_type": request.form.get("oligo_type", ""),
    }


def _render_form(reagent, oligo=None, form=None, error=None):
    """Render the oligo profile form for creation or editing.

    :param reagent: owning reagent.
    :param oligo: existing profile on an edit page, None on creation.
    :param form: field values to fill the inputs with.
    :param error: validation message to show, or None.
    :return: the rendered template response with HTTP 200.
    """
    return render_template(
        "oligos/form.html",
        reagent=reagent,
        oligo=oligo,
        form=form or {"protocol": "sequencing"},
        error=error,
    ), 200


@web.get("/oligos")
def list_oligos():
    """Render the oligo profile list.

    :return: the list page.
    """
    project = current_project()
    pagination = pagination_for(oligo_service.count_oligos(project_id=project.id))
    return render_template(
        "oligos/list.html",
        oligos=oligo_service.list_oligos(
            limit=pagination["per_page"],
            offset=pagination["offset"],
            project_id=project.id,
        ),
        pagination=pagination,
    ), 200


@web.get("/reagents/<int:reagent_id>/oligo/new")
def new_oligo(reagent_id: int):
    """Render the create form for an oligo profile.

    :return: the empty form page.
    :failure: HTTP 404 when the reagent does not exist.
    """
    reagent = oligo_service.get_reagent(reagent_id)
    if reagent is None:
        abort(404)
    return _render_form(reagent)


@web.post("/reagents/<int:reagent_id>/oligo")
def create_oligo(reagent_id: int):
    """Create an oligo profile, optionally storing its DNA.

    :return: a redirect to the reagent on success, or the form with the error.
    :failure: HTTP 404 when the reagent does not exist.
    """
    reagent = oligo_service.get_reagent(reagent_id)
    if reagent is None:
        abort(404)

    form = _form_values()
    try:
        oligo_service.create_oligo(
            reagent_id=reagent_id,
            sequence=form["sequence"] or None,
            code=form["code"] or None,
            protocol=form["protocol"],
            oligo_type=form["oligo_type"] or None,
        )
    except ValueError as error:
        return _render_form(reagent, form=form, error=str(error))

    flash("Oligo profile created.")
    return redirect(url_for("web.reagent_detail", reagent_id=reagent_id))


@web.get("/oligos/<int:oligo_id>/edit")
def edit_oligo(oligo_id: int):
    """Render the edit form of one oligo profile.

    :return: the filled form page.
    :failure: HTTP 404 when the profile does not exist.
    """
    oligo = oligo_service.get_oligo_by_id(oligo_id)
    if oligo is None:
        abort(404)

    form = {
        "code": oligo.code or "",
        "protocol": oligo.protocol,
        "oligo_type": oligo.oligo_type or "",
    }
    return _render_form(oligo.reagent, oligo=oligo, form=form)


@web.post("/oligos/<int:oligo_id>")
def update_oligo(oligo_id: int):
    """Apply the edit form of one oligo profile.

    :return: a redirect to the reagent on success, or the form with the error.
    :failure: HTTP 404 when the profile does not exist.
    """
    oligo = oligo_service.get_oligo_by_id(oligo_id)
    if oligo is None:
        abort(404)

    form = _form_values()
    try:
        oligo_service.update_oligo(
            oligo_id,
            updates={
                "code": form["code"] or None,
                "protocol": form["protocol"],
                "oligo_type": form["oligo_type"] or None,
            },
        )
    except ValueError as error:
        return _render_form(oligo.reagent, oligo=oligo, form=form, error=str(error))

    flash("Oligo profile updated.")
    return redirect(url_for("web.reagent_detail", reagent_id=oligo.reagent_id))


@web.post("/oligos/<int:oligo_id>/delete")
def delete_oligo(oligo_id: int):
    """Delete an oligo profile, keeping the reagent and its sequence.

    :return: a redirect to the reagent.
    :failure: HTTP 404 when the profile does not exist.
    """
    oligo = oligo_service.get_oligo_by_id(oligo_id)
    if oligo is None:
        abort(404)

    reagent_id = oligo.reagent_id
    oligo_service.delete_oligo(oligo_id)
    flash("Oligo profile deleted.")
    return redirect(url_for("web.reagent_detail", reagent_id=reagent_id))


@web.get("/reagents/<int:reagent_id>/sequencing-primers")
def sequencing_primers(reagent_id: int):
    """Render the sequencing primer map of a vector.

    :return: the primer map page.
    :failure: HTTP 404 when the reagent does not exist; a redirect with the
        error when it has no DNA sequence.
    """
    reagent = oligo_service.get_reagent(reagent_id)
    if reagent is None:
        abort(404)

    try:
        content = oligo_service.sequencing_primer_map(reagent_id)
    except ValueError as error:
        flash(str(error))
        return redirect(url_for("web.reagent_detail", reagent_id=reagent_id))

    return render_template("oligos/primer_map.html", reagent=reagent, content=content), 200


@web.get("/reagents/<int:reagent_id>/oligo-map")
def oligo_map(reagent_id: int):
    """Draw and return the oligo map of a vector as a PDF.

    :return: the PDF document, displayed inline.
    :failure: HTTP 404 when the reagent does not exist; a redirect with the
        error when it has no DNA sequence.
    """
    if oligo_service.get_reagent(reagent_id) is None:
        abort(404)

    try:
        pdf = oligo_service.oligo_map_pdf(reagent_id)
    except ValueError as error:
        flash(str(error))
        return redirect(url_for("web.reagent_detail", reagent_id=reagent_id))

    return Response(
        pdf,
        mimetype="application/pdf",
        headers={"Content-Disposition": f"inline; filename=oligo-map-{reagent_id}.pdf"},
    )
