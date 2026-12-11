"""JSON API endpoints for ReagentVault user authentication.

Role: exposes login, logout, and current-user endpoints of the JSON API.

Direction of control: credentials are verified by the user service and the
resulting session identifier is stored in the Flask session.

Known gaps: no login rate limiting exists yet, which is a tracked security
hardening item.

CSRF flow for clients: the client calls GET /api/auth/csrf to obtain a token
and the session cookie that goes with it, then sends the token in the
X-CSRFToken header on every POST, PUT, and DELETE, including login. Login
clears the session, which invalidates the old token, so login returns a fresh
token for the new session. Logout also clears the session; the client must
fetch a new token before its next write.
"""

from flask import jsonify, request, session
from flask_wtf.csrf import generate_csrf

from ..login_throttle import login_retry_after, record_login_failure, reset_login_failures
from ..services import UserService
from . import api

user_service = UserService()


@api.get("/auth/csrf")
def csrf_token():
    """Issue a CSRF token bound to the current session.

    :return: JSON response with ``csrf_token``; HTTP 200. The response also
        sets the session cookie that the token is bound to.
    """
    return jsonify(csrf_token=generate_csrf()), 200


@api.post("/auth/login")
def login():
    """Authenticate a user and open a session.

    :return: JSON response with the authenticated user and a fresh
        ``csrf_token`` for the new session; HTTP 200 on success, HTTP 401 when
        credentials are invalid, HTTP 429 when too many attempts failed.
    """
    payload = request.get_json(silent=True) or {}
    email = payload.get("email")

    retry_after = login_retry_after(email)
    if retry_after:
        return jsonify(error=f"Too many login attempts. Try again in {retry_after} seconds."), 429

    user = user_service.authenticate(
        email=email,
        password=payload.get("password"),
    )
    if user is None:
        record_login_failure(email)
        return jsonify(error="Invalid email or password."), 401

    reset_login_failures(email)
    session.clear()
    session["user_id"] = user.id
    return jsonify(user=user.to_dict(), csrf_token=generate_csrf()), 200


@api.post("/auth/logout")
def logout():
    """Close the current user session.

    :return: JSON response confirming session closure; HTTP 200 on success.
    """
    session.clear()
    return jsonify(status="ok"), 200


@api.get("/auth/me")
def me():
    """Return the currently authenticated user.

    :return: JSON response with the user; HTTP 200 when authenticated, HTTP
        401 when no valid session exists.
    """
    user_id = session.get("user_id")
    user = user_service.get_user(user_id)
    if user is None:
        return jsonify(error="Not authenticated."), 401

    return jsonify(user=user.to_dict()), 200
