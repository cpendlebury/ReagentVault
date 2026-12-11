"""Web user administration pages for ReagentVault.

Role: lists, creates, edits, and deletes user accounts and their ADMIN role.

Direction of control: form values arrive here, UserService validates and
persists them, and the templates render the result. Every route needs a
signed-in administrator.

Known gaps: no password policy beyond the minimum length, no email verification,
and no per-lab access control.
"""

from functools import wraps

from flask import abort, flash, redirect, render_template, request, session, url_for

from ..services import UserService
from . import project_optional, web
from .pagination import pagination_for

user_service = UserService()


def admin_required(view):
    """Allow the route only to signed-in administrators.

    :param view: route function to wrap.
    :return: the wrapped function.
    :failure: redirects to the login page without a session, and raises HTTP
        403 for a signed-in user without the ADMIN role.
    """

    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("user_id") is None:
            return redirect(url_for("web.login"))
        if not user_service.is_admin(session.get("user_id")):
            abort(403)
        return view(*args, **kwargs)

    return wrapped


def _form_values() -> dict:
    """Read the user form fields from the request.

    :return: dictionary with email, password, confirmation, and the admin flag.
    """
    return {
        "email": request.form.get("email", ""),
        "password": request.form.get("password", ""),
        "password_confirm": request.form.get("password_confirm", ""),
        "admin": request.form.get("admin") == "on",
    }


def _render_form(user=None, form=None, error=None):
    """Render the user form for creation or editing.

    :param user: existing user on an edit page, None on creation.
    :param form: field values to fill the inputs with.
    :param error: validation message to show, or None.
    :return: the rendered template response with HTTP 200.
    """
    return render_template("users/form.html", user=user, form=form or {}, error=error), 200


@web.get("/users")
@admin_required
@project_optional
def list_users():
    """Render the user list.

    :return: the list page.
    """
    pagination = pagination_for(user_service.count_users())
    return render_template(
        "users/list.html",
        users=user_service.list_users(limit=pagination["per_page"], offset=pagination["offset"]),
        pagination=pagination,
    ), 200


@web.get("/users/new")
@admin_required
@project_optional
def new_user():
    """Render the create form for a user.

    :return: the empty form page.
    """
    return _render_form()


@web.post("/users")
@admin_required
@project_optional
def create_user():
    """Create a user from the submitted form.

    :return: a redirect to the list, or the form with the error.
    """
    form = _form_values()
    try:
        if form["password"] != form["password_confirm"]:
            raise ValueError("The two passwords do not match.")
        user = user_service.create_user(email=form["email"], password=form["password"])
        user_service.set_user_role(user.id, "ADMIN" if form["admin"] else "USER")
    except ValueError as error:
        return _render_form(form=form, error=str(error))

    flash(f"Created user '{user.email}'.")
    return redirect(url_for("web.list_users"))


@web.get("/users/<int:user_id>/edit")
@admin_required
@project_optional
def edit_user(user_id: int):
    """Render the edit form of one user.

    :return: the filled form page.
    :failure: HTTP 404 when the user does not exist.
    """
    user = user_service.get_user(user_id)
    if user is None:
        abort(404)

    form = {
        "email": user.email,
        "admin": user.role is not None and user.role.role == "ADMIN",
    }
    return _render_form(user=user, form=form)


@web.post("/users/<int:user_id>")
@admin_required
@project_optional
def update_user(user_id: int):
    """Apply the edit form of one user.

    :return: a redirect to the list on success, or the form with the error.
    :failure: HTTP 404 when the user does not exist.
    """
    user = user_service.get_user(user_id)
    if user is None:
        abort(404)

    form = _form_values()
    try:
        if form["password"] != form["password_confirm"]:
            raise ValueError("The two passwords do not match.")
        # Validate everything before the first write, because each service
        # call commits on its own.
        clean_email = (form["email"] or "").strip().lower()
        existing = user_service.get_user_by_email(clean_email)
        if existing is not None and existing.id != user.id:
            raise ValueError(f"User '{clean_email}' already exists.")
        if form["password"] and len(form["password"]) < 8:
            raise ValueError("User password must be at least 8 characters long.")

        user_service.update_user_email(user_id, clean_email)
        if form["password"]:
            user_service.set_password(user_id, form["password"])
        user_service.set_user_role(user_id, "ADMIN" if form["admin"] else "USER")
    except ValueError as error:
        return _render_form(user=user, form=form, error=str(error))

    flash(f"Updated user '{form['email']}'.")
    return redirect(url_for("web.list_users"))


@web.post("/users/<int:user_id>/delete")
@admin_required
@project_optional
def delete_user(user_id: int):
    """Delete a user account, refusing the signed-in account.

    :return: a redirect to the list.
    :failure: HTTP 404 when the user does not exist.
    """
    if user_id == session.get("user_id"):
        flash("You cannot delete your own account.")
        return redirect(url_for("web.list_users"))

    if not user_service.delete_user(user_id):
        abort(404)

    flash("User deleted.")
    return redirect(url_for("web.list_users"))
