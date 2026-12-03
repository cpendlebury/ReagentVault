"""JSON API endpoints for ReagentVault user authentication.

Role: exposes login, logout, and current-user endpoints of the JSON API.

Direction of control: credentials are verified by the user service and the
resulting session identifier is stored in the Flask session.

Known gaps: no user registration endpoint and no login rate limiting exist
yet; both are tracked security hardening items.
"""

from flask import jsonify, request, session

from ..services import UserService
from . import api

user_service = UserService()


@api.post("/auth/login")
def login():
    """Authenticate a user and open a session.

    :return: JSON response with the authenticated user; HTTP 200 on success,
        HTTP 401 when credentials are invalid.
    """
    payload = request.get_json(silent=True) or {}
    user = user_service.authenticate(
        email=payload.get("email"),
        password=payload.get("password"),
    )
    if user is None:
        return jsonify(error="Invalid email or password."), 401

    session.clear()
    session["user_id"] = user.id
    return jsonify(user=user.to_dict()), 200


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
