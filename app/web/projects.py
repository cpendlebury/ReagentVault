"""Web lab and project administration pages for ReagentVault.

Role: lists the projects a user can read, switches the active project, and
manages labs, projects, and project membership. Global ADMIN users manage labs
and create or delete projects; project ADMIN users manage their project and its
members.

Direction of control: form values arrive here, AccessService validates them,
and the templates render the result. Successful writes redirect.

Known gaps: labs and projects are listed without pagination, and there is no
audit of membership changes.
"""

from flask import abort, flash, redirect, render_template, request, session, url_for

from ..services import AccessService, UserService
from ..services.access_service import ACCESS_LEVELS
from . import web

access_service = AccessService()
user_service = UserService()


def _require_global_admin():
    """Abort unless the signed-in user is a global administrator.

    :failure: HTTP 403 for everybody else.
    """
    if not user_service.is_admin(session.get("user_id")):
        abort(403)


def _readable_project_or_404(project_id: int):
    """Fetch a project the signed-in user may read.

    :param project_id: project identifier.
    :return: the Project.
    :failure: HTTP 404 when it is absent or unreadable.
    """
    project = access_service.get_project(project_id)
    if project is None or not access_service.can_read(session.get("user_id"), project.id):
        abort(404)
    return project


def _admin_project_or_404(project_id: int):
    """Fetch a project the signed-in user may administer.

    :param project_id: project identifier.
    :return: the Project.
    :failure: HTTP 404 when absent, HTTP 403 without ADMIN access.
    """
    project = access_service.get_project(project_id)
    if project is None:
        abort(404)
    if not access_service.can_admin(session.get("user_id"), project.id):
        abort(403)
    return project


# ---------------------------------------------------------------------
# Project selection
# ---------------------------------------------------------------------


@web.get("/projects")
def list_projects():
    """List the projects the signed-in user can read, grouped by lab.

    :return: the project list page.
    """
    projects = access_service.readable_projects(session.get("user_id"))
    grouped: dict = {}
    for project in projects:
        grouped.setdefault(project.lab, []).append(project)

    return render_template(
        "projects/list.html",
        grouped_projects=grouped,
        current_project_id=session.get("project_id"),
    ), 200


@web.get("/projects/select")
def select_project():
    """Make one readable project the active project.

    :return: a redirect to the reagent list.
    :failure: HTTP 404 when the project is absent or unreadable.
    """
    project_id = request.args.get("project_id", type=int)
    project = _readable_project_or_404(project_id)
    session["project_id"] = project.id
    flash(f"Switched to project '{project.name}'.")
    return redirect(url_for("web.list_reagents"))


# ---------------------------------------------------------------------
# Labs, managed by global administrators
# ---------------------------------------------------------------------


@web.get("/labs")
def list_labs():
    """List all labs.

    :return: the lab list page.
    :failure: HTTP 403 for non-administrators.
    """
    _require_global_admin()
    return render_template("labs/list.html", labs=access_service.list_labs()), 200


@web.get("/labs/new")
def new_lab():
    """Render the create form for a lab.

    :return: the empty form page.
    :failure: HTTP 403 for non-administrators.
    """
    _require_global_admin()
    return render_template("labs/form.html", lab=None, form={"status": "ACTIVE"}, error=None), 200


@web.post("/labs")
def create_lab():
    """Create a lab from the submitted form.

    :return: a redirect to the list, or the form with the error.
    :failure: HTTP 403 for non-administrators.
    """
    _require_global_admin()
    form = {
        "name": request.form.get("name", ""),
        "description": request.form.get("description", ""),
        "status": request.form.get("status", ""),
    }
    try:
        lab = access_service.create_lab(
            name=form["name"],
            description=form["description"] or None,
            status=form["status"] or "ACTIVE",
        )
    except ValueError as error:
        return render_template("labs/form.html", lab=None, form=form, error=str(error)), 200

    flash(f"Created lab '{lab.name}'.")
    return redirect(url_for("web.list_labs"))


@web.get("/labs/<int:lab_id>/edit")
def edit_lab(lab_id: int):
    """Render the edit form of one lab.

    :return: the filled form page.
    :failure: HTTP 403 for non-administrators, HTTP 404 when absent.
    """
    _require_global_admin()
    lab = access_service.get_lab(lab_id)
    if lab is None:
        abort(404)

    form = {"name": lab.name, "description": lab.description or "", "status": lab.status}
    return render_template("labs/form.html", lab=lab, form=form, error=None), 200


@web.post("/labs/<int:lab_id>")
def update_lab(lab_id: int):
    """Apply the edit form of one lab.

    :return: a redirect to the list on success, or the form with the error.
    :failure: HTTP 403 for non-administrators, HTTP 404 when absent.
    """
    _require_global_admin()
    lab = access_service.get_lab(lab_id)
    if lab is None:
        abort(404)

    form = {
        "name": request.form.get("name", ""),
        "description": request.form.get("description", ""),
        "status": request.form.get("status", ""),
    }
    try:
        access_service.update_lab(
            lab_id,
            updates={
                "name": form["name"],
                "description": form["description"] or None,
                "status": form["status"] or "ACTIVE",
            },
        )
    except ValueError as error:
        return render_template("labs/form.html", lab=lab, form=form, error=str(error)), 200

    flash("Lab updated.")
    return redirect(url_for("web.list_labs"))


@web.post("/labs/<int:lab_id>/delete")
def delete_lab(lab_id: int):
    """Delete a lab that has no projects.

    :return: a redirect to the list, with a flash message when projects remain.
    :failure: HTTP 403 for non-administrators.
    """
    _require_global_admin()
    try:
        deleted = access_service.delete_lab(lab_id)
    except ValueError as error:
        flash(str(error))
        return redirect(url_for("web.list_labs"))

    if not deleted:
        abort(404)

    flash("Lab deleted.")
    return redirect(url_for("web.list_labs"))


# ---------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------


@web.get("/projects/new")
def new_project():
    """Render the create form for a project.

    :return: the empty form page.
    :failure: HTTP 403 for non-administrators.
    """
    _require_global_admin()
    return render_template(
        "projects/form.html",
        project=None,
        labs=access_service.list_labs(),
        form={"status": "ACTIVE"},
        error=None,
    ), 200


@web.post("/projects")
def create_project():
    """Create a project from the submitted form.

    :return: a redirect to the project, or the form with the error.
    :failure: HTTP 403 for non-administrators.
    """
    _require_global_admin()
    form = {
        "lab_id": request.form.get("lab_id", ""),
        "name": request.form.get("name", ""),
        "description": request.form.get("description", ""),
        "status": request.form.get("status", ""),
    }
    try:
        lab_id = int(form["lab_id"])
        project = access_service.create_project(
            lab_id=lab_id,
            name=form["name"],
            description=form["description"] or None,
            status=form["status"] or "ACTIVE",
        )
    except (TypeError, ValueError) as error:
        return render_template(
            "projects/form.html",
            project=None,
            labs=access_service.list_labs(),
            form=form,
            error=str(error) or "Choose a lab.",
        ), 200

    flash(f"Created project '{project.name}'.")
    return redirect(url_for("web.project_detail", project_id=project.id))


@web.get("/projects/<int:project_id>")
def project_detail(project_id: int):
    """Render the detail page of one project with its members.

    :return: the detail page.
    :failure: HTTP 404 when the project is absent or unreadable.
    """
    project = _readable_project_or_404(project_id)
    can_admin = access_service.can_admin(session.get("user_id"), project.id)
    members = access_service.list_members(project.id) if can_admin else []

    return render_template(
        "projects/detail.html",
        project=project,
        can_admin=can_admin,
        members=members,
        access_levels=ACCESS_LEVELS,
    ), 200


@web.get("/projects/<int:project_id>/edit")
def edit_project(project_id: int):
    """Render the edit form of one project.

    :return: the filled form page.
    :failure: HTTP 404 when absent, HTTP 403 without ADMIN access.
    """
    project = _admin_project_or_404(project_id)
    form = {
        "lab_id": project.lab_id,
        "name": project.name,
        "description": project.description or "",
        "status": project.status,
    }
    return render_template(
        "projects/form.html",
        project=project,
        labs=access_service.list_labs(),
        form=form,
        error=None,
    ), 200


@web.post("/projects/<int:project_id>")
def update_project(project_id: int):
    """Apply the edit form of one project.

    :return: a redirect to the project on success, or the form with the error.
    :failure: HTTP 404 when absent, HTTP 403 without ADMIN access.
    """
    project = _admin_project_or_404(project_id)
    form = {
        "lab_id": project.lab_id,
        "name": request.form.get("name", ""),
        "description": request.form.get("description", ""),
        "status": request.form.get("status", ""),
    }
    try:
        access_service.update_project(
            project_id,
            updates={
                "name": form["name"],
                "description": form["description"] or None,
                "status": form["status"] or "ACTIVE",
            },
        )
    except ValueError as error:
        return render_template(
            "projects/form.html",
            project=project,
            labs=access_service.list_labs(),
            form=form,
            error=str(error),
        ), 200

    flash("Project updated.")
    return redirect(url_for("web.project_detail", project_id=project_id))


@web.post("/projects/<int:project_id>/delete")
def delete_project(project_id: int):
    """Delete a project with no records.

    :return: a redirect to the project list, with a flash message on refusal.
    :failure: HTTP 403 for non-administrators.
    """
    _require_global_admin()
    try:
        deleted = access_service.delete_project(project_id)
    except ValueError as error:
        flash(str(error))
        return redirect(url_for("web.project_detail", project_id=project_id))

    if not deleted:
        abort(404)

    flash("Project deleted.")
    return redirect(url_for("web.list_projects"))


# ---------------------------------------------------------------------
# Project membership
# ---------------------------------------------------------------------


@web.post("/projects/<int:project_id>/members")
def add_project_member(project_id: int):
    """Add a user to a project by email address.

    :return: a redirect to the project.
    :failure: HTTP 404 when absent, HTTP 403 without ADMIN access.
    """
    project = _admin_project_or_404(project_id)
    email = request.form.get("email", "")
    user = user_service.get_user_by_email(email)
    if user is None:
        flash(f"User '{email}' does not exist.")
        return redirect(url_for("web.project_detail", project_id=project.id))

    try:
        access_service.add_member(project.id, user.id, request.form.get("access_level", "READ"))
    except ValueError as error:
        flash(str(error))
    else:
        flash(f"Added {user.email} to the project.")
    return redirect(url_for("web.project_detail", project_id=project.id))


@web.post("/projects/<int:project_id>/members/<int:member_id>")
def update_project_member(project_id: int, member_id: int):
    """Change the access level of a project membership.

    :return: a redirect to the project.
    :failure: HTTP 404 when absent, HTTP 403 without ADMIN access.
    """
    project = _admin_project_or_404(project_id)
    member = access_service.get_member(member_id)
    if member is None or member.project_id != project.id:
        abort(404)

    try:
        access_service.update_member(member_id, request.form.get("access_level", ""))
    except ValueError as error:
        flash(str(error))
    else:
        flash("Access level updated.")
    return redirect(url_for("web.project_detail", project_id=project.id))


@web.post("/projects/<int:project_id>/members/<int:member_id>/delete")
def delete_project_member(project_id: int, member_id: int):
    """Remove a membership from a project.

    :return: a redirect to the project.
    :failure: HTTP 404 when absent, HTTP 403 without ADMIN access.
    """
    project = _admin_project_or_404(project_id)
    member = access_service.get_member(member_id)
    if member is None or member.project_id != project.id:
        abort(404)

    access_service.remove_member(member_id)
    flash("Member removed.")
    return redirect(url_for("web.project_detail", project_id=project.id))
