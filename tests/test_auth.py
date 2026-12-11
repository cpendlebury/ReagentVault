"""Tests for the ReagentVault authentication endpoints and API guard."""

import pytest

from app import create_app
from app.config import TestingConfig
from app.db import db
from app.services import UserService


@pytest.fixture()
def app():
    """Create a fresh application instance backed by in-memory SQLite."""
    app = create_app(config_object=TestingConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    """Return a test client authenticated as a seeded user."""
    from app.services import AccessService, UserService

    with app.app_context():
        user = UserService().create_user(email="auth@example.com", password="test-password-123")
        access = AccessService()
        lab = access.create_lab("Test Lab")
        project = access.create_project(lab.id, "Test Project")
        access.add_member(project.id, user.id, "ADMIN")

    test_client = app.test_client()
    login = test_client.post(
        "/api/auth/login",
        json={"email": "auth@example.com", "password": "test-password-123"},
    )
    assert login.status_code == 200
    return test_client


def test_health_is_exempt_from_authentication(app):
    """The health endpoint must answer without a session."""
    response = app.test_client().get("/api/health")
    assert response.status_code == 200


def test_login_with_valid_credentials(client):
    """A user with valid credentials receives a session and a user payload."""
    response = client.post("/api/auth/login", json={"email": "auth@example.com", "password": "test-password-123"})
    assert response.status_code == 200
    body = response.get_json()
    assert body["user"]["email"] == "auth@example.com"


def test_login_with_invalid_credentials_returns_401(client):
    """A user with invalid credentials receives a 401 and no new session."""
    response = client.post("/api/auth/login", json={"email": "auth@example.com", "password": "wrong-password"})
    assert response.status_code == 401


def test_current_user_requires_authentication(app):
    """An unauthenticated client cannot read the current user."""
    response = app.test_client().get("/api/auth/me")
    assert response.status_code == 401


def test_logout_ends_the_session(client):
    """Logging out clears the session and ends the user context."""
    client.post("/api/auth/login", json={"email": "auth@example.com", "password": "test-password-123"})
    me = client.get("/api/auth/me")
    assert me.status_code == 200

    logout = client.post("/api/auth/logout")
    assert logout.status_code == 200

    me_after = client.get("/api/auth/me")
    assert me_after.status_code == 401


def test_protected_api_endpoint_requires_authentication(app):
    """Unauthenticated access to a protected API endpoint is rejected."""
    response = app.test_client().get("/api/reagents")
    assert response.status_code == 401


def test_authenticated_user_can_access_protected_api(client):
    """An authenticated user may list reagents."""
    response = client.get("/api/reagents")
    assert response.status_code == 200
