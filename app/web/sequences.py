"""Web sequence pages for ReagentVault.

Role: renders and applies the sequence forms, the sequence detail hub with its
computed properties and feature editor, the feature forms, and the GenBank and
FASTA downloads.

Direction of control: form values arrive here, SequenceStoreService validates
them, and the templates render the result. Successful writes redirect, so a
browser refresh does not resubmit.

Known gaps: restriction and assembly panels are separate pages added in the
next change. Sequences are listed on the reagent detail page rather than in
their own list page.
"""

import io

from flask import Response, abort, flash, redirect, render_template, request, url_for
from reportlab.lib.colors import HexColor
from reportlab.pdfgen.canvas import Canvas

from ..services import ReagentService, SequenceStoreService
from ..services.sequence_service import (
    DNA_FEATURE_TYPES,
    PROTEIN_FEATURE_TYPES,
    RNA_FEATURE_TYPES,
    SequenceService,
)
from . import web
from .forms import parse_int
from .scope import current_project

sequence_store_service = SequenceStoreService()
reagent_service = ReagentService()

# Feature taxonomy per sequence type, used to fill the feature type selects.
_FEATURE_TYPES = {
    "DNA": DNA_FEATURE_TYPES,
    "RNA": RNA_FEATURE_TYPES,
    "PROTEIN": PROTEIN_FEATURE_TYPES,
}

# Default drawing colours for the vector map. The legacy map read colours from
# the database per reagent type; ReagentVault has no colour taxonomy yet, so a
# fixed palette covers every DNA feature type and the four legend entries.
_VECTOR_MAP_COLORS = {
    "5' Cloning Site": HexColor("#1f77b4"),
    "3' Cloning Site": HexColor("#1f77b4"),
    "5' Linker": HexColor("#ff7f0e"),
    "3' Linker": HexColor("#ff7f0e"),
    "cDNA": HexColor("#2ca02c"),
    "Cleavage Site": HexColor("#d62728"),
    "Intron": HexColor("#9467bd"),
    "Miscellaneous": HexColor("#7f7f7f"),
    "Origin of Replication": HexColor("#8c564b"),
    "PolyA Tail": HexColor("#e377c2"),
    "Promoter": HexColor("#bcbd22"),
    "Restriction Site": HexColor("#17becf"),
    "Selectable Marker": HexColor("#ffbb78"),
    "Tag": HexColor("#98df8a"),
    "Transcription Terminator": HexColor("#c5b0d5"),
}


# ---------------------------------------------------------------------
# Sequence forms
# ---------------------------------------------------------------------


def _sequence_form_values() -> dict:
    """Read the sequence form fields from the request.

    :return: dictionary with the sequence fields as submitted.
    """
    return {
        "sequence_type": request.form.get("sequence_type", "DNA"),
        "role": request.form.get("role", "sequence"),
        "sequence": request.form.get("sequence", ""),
        "frame": request.form.get("frame", ""),
        "start": request.form.get("start", ""),
        "end": request.form.get("end", ""),
    }


def _render_sequence_form(reagent_id: int, record=None, form=None, error=None):
    """Render the sequence form for creation or editing.

    :param reagent_id: owning reagent identifier.
    :param record: existing sequence on an edit page, None on creation.
    :param form: field values to fill the inputs with.
    :param error: validation message to show, or None.
    :return: the rendered template response with HTTP 200.
    """
    return render_template(
        "sequences/form.html",
        reagent_id=reagent_id,
        sequence=record,
        form=form or {},
        error=error,
    ), 200


@web.get("/reagents/<int:reagent_id>/sequences/new")
def new_sequence(reagent_id: int):
    """Render the create form for a sequence of a reagent.

    :return: the empty form page.
    :failure: HTTP 404 when the reagent does not exist.
    """
    if sequence_store_service.get_reagent(reagent_id) is None:
        abort(404)
    return _render_sequence_form(reagent_id, form={"sequence_type": "DNA", "role": "sequence"})


@web.post("/reagents/<int:reagent_id>/sequences")
def create_sequence(reagent_id: int):
    """Create a sequence from the submitted form.

    :return: a redirect to the new sequence, or the form with the error.
    :failure: HTTP 404 when the reagent does not exist.
    """
    if sequence_store_service.get_reagent(reagent_id) is None:
        abort(404)

    form = _sequence_form_values()
    try:
        record = sequence_store_service.create_sequence(
            reagent_id=reagent_id,
            sequence=form["sequence"],
            sequence_type=form["sequence_type"],
            role=form["role"] or None,
            frame=parse_int(form["frame"], "Frame", 1),
            start=parse_int(form["start"], "Start", 1),
            end=parse_int(form["end"], "End", 1),
        )
    except ValueError as error:
        return _render_sequence_form(reagent_id, form=form, error=str(error))

    if record is None:
        abort(404)
    flash(f"Stored a {record.sequence_type} sequence with role '{record.role}'.")
    return redirect(url_for("web.sequence_detail", sequence_id=record.id))


@web.get("/sequences/<int:sequence_id>/edit")
def edit_sequence(sequence_id: int):
    """Render the edit form of one sequence.

    :return: the filled form page.
    :failure: HTTP 404 when the sequence does not exist.
    """
    record = sequence_store_service.get_sequence(sequence_id)
    if record is None:
        abort(404)

    form = {
        "sequence_type": record.sequence_type,
        "role": record.role,
        "sequence": record.sequence,
        "frame": record.frame if record.frame is not None else "",
        "start": record.start if record.start is not None else "",
        "end": record.end if record.end is not None else "",
    }
    return _render_sequence_form(record.reagent_id, record=record, form=form)


@web.post("/sequences/<int:sequence_id>")
def update_sequence(sequence_id: int):
    """Apply the edit form of one sequence.

    :return: a redirect to the sequence on success, or the form with the error.
    :failure: HTTP 404 when the sequence does not exist.
    """
    record = sequence_store_service.get_sequence(sequence_id)
    if record is None:
        abort(404)

    form = _sequence_form_values()
    try:
        updated = sequence_store_service.update_sequence(
            sequence_id,
            updates={
                "sequence_type": form["sequence_type"],
                "role": form["role"] or None,
                "sequence": form["sequence"],
                "frame": parse_int(form["frame"], "Frame", 1),
                "start": parse_int(form["start"], "Start", 1),
                "end": parse_int(form["end"], "End", 1),
            },
        )
    except ValueError as error:
        return _render_sequence_form(record.reagent_id, record=record, form=form, error=str(error))

    if updated is None:
        abort(404)
    flash("Sequence updated.")
    return redirect(url_for("web.sequence_detail", sequence_id=updated.id))


@web.post("/sequences/<int:sequence_id>/delete")
def delete_sequence(sequence_id: int):
    """Delete a sequence and its features.

    :return: a redirect to the owning reagent.
    :failure: HTTP 404 when the sequence does not exist.
    """
    record = sequence_store_service.get_sequence(sequence_id)
    if record is None:
        abort(404)

    reagent_id = record.reagent_id
    sequence_store_service.delete_sequence(sequence_id)
    flash("Sequence deleted.")
    return redirect(url_for("web.reagent_detail", reagent_id=reagent_id))


# ---------------------------------------------------------------------
# Sequence detail hub
# ---------------------------------------------------------------------


def _render_sequence_detail(sequence_id: int, feature_form=None, feature_error=None):
    """Render the sequence detail page.

    :param sequence_id: stored sequence identifier.
    :param feature_form: feature values to keep in the add form after an error.
    :param feature_error: feature validation message to show, or None.
    :return: the rendered template response with HTTP 200.
    :failure: HTTP 404 when the sequence does not exist. A property
        calculation that refuses the sequence is shown on the page, not raised.
    """
    record = sequence_store_service.get_sequence(sequence_id)
    if record is None:
        abort(404)

    properties = None
    properties_error = None
    try:
        properties = sequence_store_service.sequence_properties(sequence_id)["properties"]
    except ValueError as error:
        properties_error = str(error)

    feature_types = _FEATURE_TYPES[record.sequence_type]
    return render_template(
        "sequences/detail.html",
        sequence=record,
        reagent=record.reagent,
        properties=properties,
        properties_error=properties_error,
        features=sequence_store_service.list_features(sequence_id),
        feature_types=feature_types,
        feature_form=feature_form or {"direction": "forward"},
        feature_error=feature_error,
    ), 200


@web.get("/sequences/<int:sequence_id>")
def sequence_detail(sequence_id: int):
    """Render the detail hub of one stored sequence.

    :return: the detail page with properties and features.
    :failure: HTTP 404 when the sequence does not exist.
    """
    return _render_sequence_detail(sequence_id)


# ---------------------------------------------------------------------
# Features of a sequence
# ---------------------------------------------------------------------


def _feature_form_values() -> dict:
    """Read the sequence feature form fields from the request.

    :return: dictionary with the feature fields as submitted.
    """
    return {
        "type": request.form.get("type", ""),
        "name": request.form.get("name", ""),
        "start": request.form.get("start", ""),
        "end": request.form.get("end", ""),
        "direction": request.form.get("direction", "forward"),
        "descriptor_type": request.form.get("descriptor_type", ""),
        "descriptor_name": request.form.get("descriptor_name", ""),
    }


@web.post("/sequences/<int:sequence_id>/features")
def create_feature(sequence_id: int):
    """Annotate a sequence with a feature.

    :return: a redirect to the sequence, or the detail page with the error.
    :failure: HTTP 404 when the sequence does not exist.
    """
    if sequence_store_service.get_sequence(sequence_id) is None:
        abort(404)

    form = _feature_form_values()
    try:
        sequence_store_service.create_feature(
            sequence_id,
            feature_type=form["type"],
            feature_name=form["name"],
            start=parse_int(form["start"], "Start") or 0,
            end=parse_int(form["end"], "End") or 0,
            direction=form["direction"],
            descriptor_type=form["descriptor_type"],
            descriptor_name=form["descriptor_name"],
        )
    except ValueError as error:
        return _render_sequence_detail(sequence_id, feature_form=form, feature_error=str(error))

    flash("Feature added.")
    return redirect(url_for("web.sequence_detail", sequence_id=sequence_id))


@web.get("/features/<int:feature_id>/edit")
def edit_feature(feature_id: int):
    """Render the edit form of one feature.

    :return: the filled form page.
    :failure: HTTP 404 when the feature does not exist.
    """
    feature = sequence_store_service.get_feature(feature_id)
    if feature is None:
        abort(404)

    form = {
        "type": feature.feature_type,
        "name": feature.feature_name,
        "start": feature.start,
        "end": feature.end,
        "direction": feature.direction,
        "descriptor_type": feature.descriptor_type,
        "descriptor_name": feature.descriptor_name,
    }
    return render_template(
        "features/form.html",
        feature=feature,
        sequence=feature.sequence,
        feature_types=_FEATURE_TYPES[feature.sequence.sequence_type],
        form=form,
        error=None,
    ), 200


@web.post("/features/<int:feature_id>")
def update_feature(feature_id: int):
    """Apply the edit form of one feature.

    :return: a redirect to the sequence on success, or the form with the error.
    :failure: HTTP 404 when the feature does not exist.
    """
    feature = sequence_store_service.get_feature(feature_id)
    if feature is None:
        abort(404)

    form = _feature_form_values()
    try:
        sequence_store_service.update_feature(
            feature_id,
            updates={
                "feature_type": form["type"],
                "feature_name": form["name"],
                "start": parse_int(form["start"], "Start") or 0,
                "end": parse_int(form["end"], "End") or 0,
                "direction": form["direction"],
                "descriptor_type": form["descriptor_type"],
                "descriptor_name": form["descriptor_name"],
            },
        )
    except ValueError as error:
        return render_template(
            "features/form.html",
            feature=feature,
            sequence=feature.sequence,
            feature_types=_FEATURE_TYPES[feature.sequence.sequence_type],
            form=form,
            error=str(error),
        ), 200

    flash("Feature updated.")
    return redirect(url_for("web.sequence_detail", sequence_id=feature.sequence_id))


@web.post("/features/<int:feature_id>/delete")
def delete_feature(feature_id: int):
    """Delete a feature.

    :return: a redirect to the annotated sequence.
    :failure: HTTP 404 when the feature does not exist.
    """
    feature = sequence_store_service.get_feature(feature_id)
    if feature is None:
        abort(404)

    sequence_id = feature.sequence_id
    sequence_store_service.delete_feature(feature_id)

    if request.headers.get("HX-Request") == "true":
        return render_template(
            "sequences/_features.html",
            features=sequence_store_service.list_features(sequence_id),
        ), 200

    flash("Feature deleted.")
    return redirect(url_for("web.sequence_detail", sequence_id=sequence_id))


# ---------------------------------------------------------------------
# Exports
# ---------------------------------------------------------------------


@web.get("/sequences/<int:sequence_id>/export/genbank")
def export_genbank(sequence_id: int):
    """Download a stored DNA sequence as a GenBank file.

    :return: the GenBank text as an attachment.
    :failure: HTTP 404 when the sequence does not exist; a redirect with the
        error when the sequence is not DNA.
    """
    record = sequence_store_service.get_sequence(sequence_id)
    if record is None:
        abort(404)

    try:
        content = sequence_store_service.genbank_content(sequence_id)
    except ValueError as error:
        flash(str(error))
        return redirect(url_for("web.sequence_detail", sequence_id=sequence_id))

    return Response(
        content,
        mimetype="text/plain",
        headers={"Content-Disposition": f"attachment; filename=reagent-{record.reagent_id}-sequence-{sequence_id}.gb"},
    )


@web.get("/sequences/<int:sequence_id>/export/fasta")
def export_fasta(sequence_id: int):
    """Download a stored sequence as a FASTA file.

    :return: the FASTA text as an attachment.
    :failure: HTTP 404 when the sequence does not exist.
    """
    record = sequence_store_service.get_sequence(sequence_id)
    if record is None:
        abort(404)

    content = sequence_store_service.fasta_content(sequence_id)
    return Response(
        content,
        mimetype="text/plain",
        headers={"Content-Disposition": f"attachment; filename=reagent-{record.reagent_id}-sequence-{sequence_id}.fasta"},
    )


# ---------------------------------------------------------------------
# Restriction analysis and assembly panels
# ---------------------------------------------------------------------


def _enzyme_list(raw: str):
    """Split a free-text enzyme field into names.

    :param raw: text with enzyme names separated by commas or whitespace.
    :return: list of names, or None when the field is empty.
    """
    names = [part for part in raw.replace(",", " ").split() if part]
    return names or None


@web.get("/sequences/<int:sequence_id>/restriction")
def restriction_analysis(sequence_id: int):
    """Run the restriction analysis of a stored DNA sequence.

    The form submits ``enzymes``, ``topology`` (linear or circular),
    ``max_cuts``, and an optional ``analysis`` checkbox. Results are only
    computed when query arguments are present, so the first visit is cheap.

    :return: the form page with the sites, bands, band report, and optional
        full analysis.
    :failure: HTTP 404 when the sequence does not exist. A calculation error is
        shown on the page; a non-DNA sequence is sent back to its detail page.
    """
    record = sequence_store_service.get_sequence(sequence_id)
    if record is None:
        abort(404)
    if record.sequence_type != "DNA":
        flash("Restriction analysis needs a DNA sequence.")
        return redirect(url_for("web.sequence_detail", sequence_id=sequence_id))

    result = None
    report = None
    analysis = None
    error = None
    enzymes_text = request.args.get("enzymes", "")
    topology = request.args.get("topology", "linear")
    max_cuts_text = request.args.get("max_cuts", "")
    run_analysis = request.args.get("analysis") == "on"

    if request.args:
        try:
            enzymes = _enzyme_list(enzymes_text)
            linear = topology != "circular"
            result = sequence_store_service.restriction_sites(sequence_id, enzymes=enzymes, linear=linear)
            if enzymes:
                report = sequence_store_service.restriction_map_report(sequence_id, enzymes)
            if run_analysis:
                analysis = sequence_store_service.restriction_analysis_text(
                    sequence_id,
                    max_cuts=parse_int(max_cuts_text, "Max cuts", 1),
                )
        except ValueError as exc:
            # The exception name is cleared when the except block ends, so the
            # message is kept in a variable the template call can still read.
            error = str(exc)

    return render_template(
        "sequences/restriction.html",
        sequence=record,
        reagent=record.reagent,
        result=result,
        report=report,
        analysis=analysis,
        error=error,
        enzymes=enzymes_text,
        topology=topology,
        max_cuts=max_cuts_text,
        run_analysis=run_analysis,
    ), 200


def _site_override(raw):
    """Parse an optional cloning site override.

    :param raw: one enzyme name, or two names separated by a comma.
    :return: the name, a tuple pair, or None when empty.
    :failure: raises ValueError for more than two names.
    """
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    parts = [part.strip() for part in cleaned.split(",") if part.strip()]
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        return tuple(parts)
    raise ValueError("A site override must be one enzyme name or two separated by a comma.")


def _render_assembly(sequence, form=None, result=None, error=None):
    """Render the assembly form and its result.

    :param sequence: stored vector sequence.
    :param form: field values to fill the inputs with.
    :param result: assembly result dictionary, or None.
    :param error: validation message to show, or None.
    :return: the rendered template response with HTTP 200.
    """
    return render_template(
        "sequences/assembly.html",
        sequence=sequence,
        reagent=sequence.reagent,
        reagents=reagent_service.list_reagents(project_id=current_project().id),
        form=form or {"strategy": "non-recombinant"},
        result=result,
        error=error,
    ), 200


@web.get("/sequences/<int:sequence_id>/assembly")
def assembly_form(sequence_id: int):
    """Render the assembly panel of a stored vector.

    :return: the empty form page.
    :failure: HTTP 404 when the sequence does not exist.
    """
    record = sequence_store_service.get_sequence(sequence_id)
    if record is None:
        abort(404)
    return _render_assembly(record)


@web.post("/sequences/<int:sequence_id>/assembly")
def assembly_run(sequence_id: int):
    """Run a vector assembly from the stored inputs and show the result.

    :return: the form page with the assembled sequence or the error.
    :failure: HTTP 404 when the sequence does not exist.
    """
    record = sequence_store_service.get_sequence(sequence_id)
    if record is None:
        abort(404)

    form = {
        "insert_id": request.form.get("insert_id", ""),
        "strategy": request.form.get("strategy", ""),
        "five_prime_site": request.form.get("five_prime_site", ""),
        "three_prime_site": request.form.get("three_prime_site", ""),
        "five_prime_linker": request.form.get("five_prime_linker", ""),
        "three_prime_linker": request.form.get("three_prime_linker", ""),
        "reverse_insert": request.form.get("reverse_insert") == "on",
    }

    try:
        insert_id = parse_int(form["insert_id"], "Insert")
        if insert_id is None:
            raise ValueError("Insert is required.")
        insert = reagent_service.get_reagent(insert_id)
        if insert is None:
            raise ValueError(f"Insert reagent {insert_id} does not exist.")
        if insert.project_id != current_project().id:
            raise ValueError(f"Insert reagent {insert_id} is outside the active project.")
        result = sequence_store_service.assemble_vector(
            vector_id=record.reagent_id,
            insert_id=insert_id,
            strategy=form["strategy"],
            five_prime_site=_site_override(form["five_prime_site"]),
            three_prime_site=_site_override(form["three_prime_site"]),
            five_prime_linker=form["five_prime_linker"] or None,
            three_prime_linker=form["three_prime_linker"] or None,
            reverse_insert=form["reverse_insert"],
        )
    except ValueError as error:
        return _render_assembly(record, form=form, error=str(error))

    return _render_assembly(record, form=form, result=result)


# ---------------------------------------------------------------------
# Vector map and reading frames
# ---------------------------------------------------------------------


@web.get("/sequences/<int:sequence_id>/vector-map")
def vector_map(sequence_id: int):
    """Draw the vector map of a stored DNA sequence as a PDF.

    The map uses the fixed default colour palette, because ReagentVault has no
    colour taxonomy yet. Features are drawn as arcs with labels and the legend.

    :return: the PDF document, displayed inline.
    :failure: HTTP 404 when the sequence does not exist; a redirect with the
        error when the sequence is not DNA or a drawing kernel refuses it.
    """
    record = sequence_store_service.get_sequence(sequence_id)
    if record is None:
        abort(404)
    if record.sequence_type != "DNA":
        flash("The vector map needs a DNA sequence.")
        return redirect(url_for("web.sequence_detail", sequence_id=sequence_id))

    features = sequence_store_service.service_features(sequence_id)
    buffer = io.BytesIO()
    canvas = Canvas(buffer)

    try:
        SequenceService.draw_vector_map_base(canvas, len(record.sequence))
        if features:
            SequenceService.draw_vector_map_arcs(canvas, len(record.sequence), features, _VECTOR_MAP_COLORS)
            SequenceService.draw_vector_map_labels(canvas, len(record.sequence), features, _VECTOR_MAP_COLORS)
        SequenceService.draw_vector_map_legend(
            canvas,
            sorted({feature.get_feature_type() for feature in features}),
            _VECTOR_MAP_COLORS,
        )
    except ValueError as exc:
        flash(str(exc))
        return redirect(url_for("web.sequence_detail", sequence_id=sequence_id))

    canvas.showPage()
    canvas.save()
    return Response(
        buffer.getvalue(),
        mimetype="application/pdf",
        headers={"Content-Disposition": f"inline; filename=vector-map-{sequence_id}.pdf"},
    )


@web.get("/sequences/<int:sequence_id>/frames")
def reading_frames(sequence_id: int):
    """Show the open reading frames and the legacy frame report of a vector.

    :return: the frames page.
    :failure: HTTP 404 when the sequence does not exist; a redirect to the
        detail page when the sequence is not DNA.
    """
    record = sequence_store_service.get_sequence(sequence_id)
    if record is None:
        abort(404)
    if record.sequence_type != "DNA":
        flash("Reading frames need a DNA sequence.")
        return redirect(url_for("web.sequence_detail", sequence_id=sequence_id))

    features = sequence_store_service.service_features(sequence_id)
    return render_template(
        "sequences/frames.html",
        sequence=record,
        reagent=record.reagent,
        orfs=SequenceService.find_vector_frames(record.sequence),
        report=SequenceService.find_vector_frames_report(str(record.reagent_id), record.sequence, features),
    ), 200
