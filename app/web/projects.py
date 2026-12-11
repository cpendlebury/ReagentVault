"""Web lab and project administration pages for ReagentVault.

Role: lists and switches projects, and manages labs, projects, and lab
membership. Access is granted per lab, so one membership covers every project
of that lab. A global ADMIN manages everything; a lab ADMIN manages the
members, projects, and details of their own lab.

Direction of control: form values arrive here, AccessService validates them,
and the templates render the result. Successful writes redirect.

Known gaps: labs and projects are listed without pagination, and there is no
audit of membership changes.
"""

from flask import abort, flash, redirect, render_template, request, session, url_for

from ..services import AccessService, UserService
from ..services.access_service import ACCESS_LEVELS
from . import project_optional, web

access_service = AccessService()
user_service = UserService()


def _require_global_admin():
    """Abort unless the signed-in user is a global administrator.

    :failure: HTTP 403 for everybody else.
    """
    if not user_service.is_admin(session.get("user_id")):
        abort(403)


def _can_admin_lab(lab_id: int) -> bool:
    """Return True when the signed-in user may administer a lab.

    :param lab_id: lab identifier.
    :return: True for a lab ADMIN or a global ADMIN.
    """
    return access_service.lab_access_level(session.get("user_id"), lab_id) == "ADMIN"


def _admin_labs() -> list:
    """List the labs the signed-in user may administer.

    :return: all labs for a global ADMIN, the ADMIN labs otherwise.
    """
    return [
        lab
        for lab in access_service.readable_labs(session.get("user_id"))
        if _can_admin_lab(lab.id)
    ]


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
    :failure: HTTP 404 when absent, HTTP 403 without ADMIN access to its lab.
    """
    project = access_service.get_project(project_id)
    if project is None:
        abort(404)
    if not access_service.can_admin(session.get("user_id"), project.id):
        abort(403)
    return project


def _readable_lab_or_404(lab_id: int):
    """Fetch a lab the signed-in user may read.

    :param lab_id: lab identifier.
    :return: the Lab.
    :failure: HTTP 404 when it is absent or unreadable.
    """
    lab = access_service.get_lab(lab_id)
    if lab is None or not access_service.lab_access_level(session.get("user_id"), lab.id):
        abort(404)
    return lab


def _admin_lab_or_404(lab_id: int):
    """Fetch a lab the signed-in user may administer.

    :param lab_id: lab identifier.
    :return: the Lab.
    :failure: HTTP 404 when absent, HTTP 403 without ADMIN access.
    """
    lab = access_service.get_lab(lab_id)
    if lab is None:
        abort(404)
    if not _can_admin_lab(lab.id):
        abort(403)
    return lab


# ---------------------------------------------------------------------
# Project selection
# ---------------------------------------------------------------------


@web.get("/projects")
@project_optional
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
        admin_labs=_admin_labs(),
    ), 200


@web.post("/projects/select")
@project_optional
def select_project():
    """Make one readable project the active project.

    A POST with a CSRF token, because it changes the session. The header form
    carries a submit button, so it also works without JavaScript.

    :return: a redirect to the reagent list.
    :failure: HTTP 404 when the project is absent or unreadable.
    """
    project_id = request.form.get("project_id", type=int)
    project = _readable_project_or_404(project_id)
    session["project_id"] = project.id
    flash(f"Switched to project '{project.name}'.")
    return redirect(url_for("web.list_reagents"))


# ---------------------------------------------------------------------
# Labs
# ---------------------------------------------------------------------


@web.get("/labs")
@project_optional
def list_labs():
    """List the labs the signed-in user can read.

    :return: the lab list page.
    """
    return render_template("labs/list.html", labs=access_service.readable_labs(session.get("user_id"))), 200


@web.get("/labs/new")
@project_optional
def new_lab():
    """Render the create form for a lab.

    :return: the empty form page.
    :failure: HTTP 403 for non-administrators.
    """
    _require_global_admin()
    return render_template("labs/form.html", lab=None, form={"status": "ACTIVE"}, error=None), 200


@web.post("/labs")
@project_optional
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


@web.get("/labs/<int:lab_id>")
@project_optional
def lab_detail(lab_id: int):
    """Render the detail page of one lab with its projects and members.

    :return: the detail page.
    :failure: HTTP 404 when the lab is absent or unreadable.
    """
    lab = _readable_lab_or_404(lab_id)
    return render_template(
        "labs/detail.html",
        lab=lab,
        projects=access_service.list_projects(lab_id=lab.id),
        members=access_service.list_members(lab.id),
        can_admin=_can_admin_lab(lab.id),
        access_levels=ACCESS_LEVELS,
        current_access=access_service.lab_access_level(session.get("user_id"), lab.id),
    ), 200


@web.get("/labs/<int:lab_id>/edit")
@project_optional
def edit_lab(lab_id: int):
    """Render the edit form of one lab.

    :return: the filled form page.
    :failure: HTTP 403 without ADMIN access, HTTP 404 when absent.
    """
    lab = _admin_lab_or_404(lab_id)
    form = {"name": lab.name, "description": lab.description or "", "status": lab.status}
    return render_template("labs/form.html", lab=lab, form=form, error=None), 200


@web.post("/labs/<int:lab_id>")
@project_optional
def update_lab(lab_id: int):
    """Apply the edit form of one lab.

    :return: a redirect to the lab on success, or the form with the error.
    :failure: HTTP 403 without ADMIN access, HTTP 404 when absent.
    """
    _admin_lab_or_404(lab_id)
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
        lab = access_service.get_lab(lab_id)
        return render_template("labs/form.html", lab=lab, form=form, error=str(error)), 200

    flash("Lab updated.")
    return redirect(url_for("web.lab_detail", lab_id=lab_id))


@web.post("/labs/<int:lab_id>/delete")
@project_optional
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
        return redirect(url_for("web.lab_detail", lab_id=lab_id))

    if not deleted:
        abort(404)

    flash("Lab deleted.")
    return redirect(url_for("web.list_labs"))


# ---------------------------------------------------------------------
# Lab membership
# ---------------------------------------------------------------------


@web.post("/labs/<int:lab_id>/members")
@project_optional
def add_lab_member(lab_id: int):
    """Add a user to a lab by email address.

    :return: a redirect to the lab.
    :failure: HTTP 403 without ADMIN access, HTTP 404 when the lab is absent.
    """
    lab = _admin_lab_or_404(lab_id)
    email = request.form.get("email", "")
    user = user_service.get_user_by_email(email)
    if user is None:
        flash(f"User '{email}' does not exist.")
        return redirect(url_for("web.lab_detail", lab_id=lab.id))

    try:
        access_service.add_member(lab.id, user.id, request.form.get("access_level", "READ"))
    except ValueError as error:
        flash(str(error))
    else:
        flash(f"Added {user.email} to the lab.")
    return redirect(url_for("web.lab_detail", lab_id=lab.id))


@web.post("/labs/<int:lab_id>/members/<int:member_id>")
@project_optional
def update_lab_member(lab_id: int, member_id: int):
    """Change the access level of a lab membership.

    :return: a redirect to the lab.
    :failure: HTTP 403 without ADMIN access, HTTP 404 when absent.
    """
    lab = _admin_lab_or_404(lab_id)
    member = access_service.get_member(member_id)
    if member is None or member.lab_id != lab.id:
        abort(404)

    try:
        access_service.update_member(member_id, request.form.get("access_level", ""))
    except ValueError as error:
        flash(str(error))
    else:
        flash("Access level updated.")
    return redirect(url_for("web.lab_detail", lab_id=lab.id))


@web.post("/labs/<int:lab_id>/members/<int:member_id>/delete")
@project_optional
def delete_lab_member(lab_id: int, member_id: int):
    """Remove a membership from a lab.

    :return: a redirect to the lab.
    :failure: HTTP 403 without ADMIN access, HTTP 404 when absent.
    """
    lab = _admin_lab_or_404(lab_id)
    member = access_service.get_member(member_id)
    if member is None or member.lab_id != lab.id:
        abort(404)

    access_service.remove_member(member_id)
    flash("Member removed.")
    return redirect(url_for("web.lab_detail", lab_id=lab.id))


# ---------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------


@web.get("/projects/new")
@project_optional
def new_project():
    """Render the create form for a project.

    :return: the empty form page.
    :failure: HTTP 403 when the user administers no lab.
    """
    labs = _admin_labs()
    if not labs:
        abort(403)
    return render_template(
        "projects/form.html",
        project=None,
        labs=labs,
        form={"status": "ACTIVE"},
        error=None,
    ), 200


@web.post("/projects")
@project_optional
def create_project():
    """Create a project from the submitted form.

    :return: a redirect to the project, or the form with the error.
    :failure: HTTP 403 when the user administers no lab.
    """
    labs = _admin_labs()
    if not labs:
        abort(403)

    form = {
        "lab_id": request.form.get("lab_id", ""),
        "name": request.form.get("name", ""),
        "description": request.form.get("description", ""),
        "status": request.form.get("status", ""),
    }
    try:
        lab_id = int(form["lab_id"])
        if not _can_admin_lab(lab_id):
            raise ValueError("You cannot add projects to that lab.")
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
            labs=labs,
            form=form,
            error=str(error) or "Choose a lab.",
        ), 200

    flash(f"Created project '{project.name}'.")
    return redirect(url_for("web.project_detail", project_id=project.id))


@web.get("/projects/<int:project_id>")
@project_optional
def project_detail(project_id: int):
    """Render the detail page of one project.

    :return: the detail page.
    :failure: HTTP 404 when the project is absent or unreadable.
    """
    project = _readable_project_or_404(project_id)
    return render_template(
        "projects/detail.html",
        project=project,
        can_admin=access_service.can_admin(session.get("user_id"), project.id),
    ), 200


@web.get("/projects/<int:project_id>/edit")
@project_optional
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
@project_optional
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
@project_optional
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
