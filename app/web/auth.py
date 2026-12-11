"""Web authentication pages for ReagentVault.

Role: renders the login form and opens or closes the browser session. It uses
the same session key and credential service as the JSON API, so one account
works for both surfaces.

Direction of control: form posts arrive here, credentials are checked by
UserService, and the resulting user identifier is stored in the Flask session.

Known gaps: no login rate limiting (shared with the API through
``app.login_throttle``). The ``next`` destination is limited to same-site
relative paths.
"""

from flask import redirect, render_template, request, session, url_for

from ..login_throttle import login_retry_after, record_login_failure, reset_login_failures
from ..services import UserService
from . import project_optional, web

user_service = UserService()


def _safe_next(value):
    """Return a same-site relative path, or None.

    Only one leading slash is accepted, so ``//host`` and ``/\\host`` cannot
    send the browser to another site after login.

    :param value: candidate path from the query string or form.
    :return: the path when it is safe, otherwise None.
    """
    cleaned = str(value or "").strip()
    if not cleaned.startswith("/") or cleaned.startswith("//") or cleaned.startswith("/\\"):
        return None
    return cleaned


@web.get("/login")
@project_optional
def login():
    """Render the login form.

    :return: the login page; a redirect to the reagent list when a user is
        already signed in.
    """
    if session.get("user_id") is not None:
        return redirect(url_for("web.list_reagents"))
    return render_template("login.html", next_url=_safe_next(request.args.get("next"))), 200


@web.post("/login")
@project_optional
def login_submit():
    """Authenticate a login form submission.

    :return: a redirect to the reagent list on success, the login page with an
        error message on failure, or HTTP 429 when too many attempts failed.
    """
    email = request.form.get("email", "")
    next_url = _safe_next(request.form.get("next"))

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
    return redirect(next_url or url_for("web.list_reagents"))


@web.post("/logout")
@project_optional
def logout():
    """Close the browser session.

    :return: a redirect to the login page.
    """
    session.clear()
    return redirect(url_for("web.login"))
