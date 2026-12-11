"""Web authentication pages for ReagentVault.

Role: renders the login form and opens or closes the browser session. It uses
the same session key and credential service as the JSON API, so one account
works for both surfaces.

Direction of control: form posts arrive here, credentials are checked by
UserService, and the resulting user identifier is stored in the Flask session.

Known gaps: no login rate limiting (tracked with the API), and the login page
does not carry a validated ``next`` destination yet.
"""

from flask import redirect, render_template, request, session, url_for

from ..login_throttle import login_retry_after, record_login_failure, reset_login_failures
from ..services import UserService
from . import project_optional, web

user_service = UserService()


@web.get("/login")
@project_optional
def login():
    """Render the login form.

    :return: the login page; a redirect to the reagent list when a user is
        already signed in.
    """
    if session.get("user_id") is not None:
        return redirect(url_for("web.list_reagents"))
    return render_template("login.html"), 200


@web.post("/login")
@project_optional
def login_submit():
    """Authenticate a login form submission.

    :return: a redirect to the reagent list on success, the login page with an
        error message on failure, or HTTP 429 when too many attempts failed.
    """
    email = request.form.get("email", "")

    retry_after = login_retry_after(email)
    if retry_after:
        return render_template(
            "login.html",
            error=f"Too many login attempts. Try again in {retry_after} seconds.",
            email=email,
        ), 429

    user = user_service.authenticate(email=email, password=request.form.get("password", ""))
    if user is None:
        record_login_failure(email)
        return render_template("login.html", error="Invalid email or password.", email=email), 200

    reset_login_failures(email)
    session.clear()
    session["user_id"] = user.id
    return redirect(url_for("web.list_reagents"))


@web.post("/logout")
@project_optional
def logout():
    """Close the browser session.

    :return: a redirect to the login page.
    """
    session.clear()
    return redirect(url_for("web.login"))
