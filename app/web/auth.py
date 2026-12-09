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

from ..services import UserService
from . import web

user_service = UserService()


@web.get("/login")
def login():
    """Render the login form.

    :return: the login page; a redirect to the reagent list when a user is
        already signed in.
    """
    if session.get("user_id") is not None:
        return redirect(url_for("web.list_reagents"))
    return render_template("login.html"), 200


@web.post("/login")
def login_submit():
    """Authenticate a login form submission.

    :return: a redirect to the reagent list on success, or the login page with
        an error message on failure.
    """
    email = request.form.get("email", "")
    user = user_service.authenticate(email=email, password=request.form.get("password", ""))
    if user is None:
        return render_template("login.html", error="Invalid email or password.", email=email), 200

    session.clear()
    session["user_id"] = user.id
    return redirect(url_for("web.list_reagents"))


@web.post("/logout")
def logout():
    """Close the browser session.

    :return: a redirect to the login page.
    """
    session.clear()
    return redirect(url_for("web.login"))
