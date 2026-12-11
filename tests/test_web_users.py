"""Tests for the ReagentVault web user administration pages."""

import pytest

from app import create_app
from app.config import TestingConfig
from app.db import db
from app.services import UserService

EMAIL = "admin@example.com"
PASSWORD = "test-password-123"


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
    """Return a test client with an administrator account, not logged in."""
    with app.app_context():
        service = UserService()
        admin = service.create_user(email=EMAIL, password=PASSWORD)
        service.set_user_role(admin.id, "ADMIN")

    return app.test_client()


def _login(client, email: str = EMAIL, password: str = PASSWORD):
    """Submit the login form and return the response."""
    return client.post("/login", data={"email": email, "password": password})


def test_users_pages_require_login_and_admin(client):
    """The user pages need a session and the ADMIN role."""
    assert client.get("/users").status_code == 302

    UserService().create_user(email="member@example.com", password=PASSWORD)
    _login(client, email="member@example.com")
    assert client.get("/users").status_code == 403

    _login(client)
    assert client.get("/users").status_code == 200
    assert client.get("/users/new").status_code == 200


def test_admin_creates_and_edits_user(client):
    """An administrator creates a user, then changes email, password, and role."""
    _login(client)

    created = client.post(
        "/users",
        data={
            "email": "new@example.com",
            "password": "new-password-1",
            "password_confirm": "new-password-1",
            "admin": "on",
        },
    )
    assert created.status_code == 302

    user = UserService().get_user_by_email("new@example.com")
    assert user is not None
    assert UserService().is_admin(user.id)

    updated = client.post(
        f"/users/{user.id}",
        data={
            "email": "renamed@example.com",
            "password": "other-password-1",
            "password_confirm": "other-password-1",
        },
    )
    assert updated.status_code == 302

    edited = UserService().get_user(user.id)
    assert edited.email == "renamed@example.com"
    assert not UserService().is_admin(user.id)
    assert UserService().authenticate("renamed@example.com", "other-password-1") is not None


def test_admin_create_validation(client):
    """Mismatched, short, and duplicate credentials are refused."""
    _login(client)

    mismatch = client.post(
        "/users",
        data={"email": "x@example.com", "password": "abcdefgh", "password_confirm": "abcdefgi"},
    )
    assert mismatch.status_code == 200
    assert b"do not match" in mismatch.data

    short = client.post(
        "/users",
        data={"email": "x@example.com", "password": "short", "password_confirm": "short"},
    )
    assert b"at least 8" in short.data

    duplicate = client.post(
        "/users",
        data={"email": EMAIL, "password": "abcdefgh", "password_confirm": "abcdefgh"},
    )
    assert b"already exists" in duplicate.data


def test_admin_deletes_user_and_cannot_delete_self(client):
    """Another account can be deleted, the signed-in one cannot."""
    _login(client)
    victim = UserService().create_user(email="victim@example.com", password=PASSWORD)

    deleted = client.post(f"/users/{victim.id}/delete")
    assert deleted.status_code == 302
    assert UserService().get_user(victim.id) is None

    admin = UserService().get_user_by_email(EMAIL)
    refused = client.post(f"/users/{admin.id}/delete", follow_redirects=True)
    assert b"cannot delete your own account" in refused.data
    assert UserService().get_user(admin.id) is not None


def test_unknown_user_pages_return_404(client):
    """Unknown user ids render the 404 page."""
    _login(client)
    assert client.get("/users/999/edit").status_code == 404
    assert client.post("/users/999/delete").status_code == 404
