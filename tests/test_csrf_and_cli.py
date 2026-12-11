"""Tests for the CSRF token flow and the create-user command.

These tests run with CSRF protection enabled. The rest of the suite disables it
through TestingConfig, which is how defect S1 in docs/security.md went unnoticed.
Keep these tests so that a regression blocking real clients fails the suite.
"""

import pytest

from app import create_app
from app.config import TestingConfig
from app.db import db
from app.services import UserService


class CsrfEnabledConfig(TestingConfig):
    """Test configuration with CSRF protection switched on."""

    WTF_CSRF_ENABLED = True


@pytest.fixture()
def app():
    """Create an application with CSRF enabled and an in-memory database.

    The app context is used only for setup and teardown. It is not held open
    while requests run, because Flask-WTF caches generated tokens in flask.g,
    which is shared by all requests inside one app context. Holding it open
    would make the login response return a stale token.
    """
    app = create_app(config_object=CsrfEnabledConfig)
    with app.app_context():
        db.create_all()
        user = UserService().create_user(email="csrf@example.com", password="test-password-123")
        # The CSRF write test creates a reagent type, which needs the global
        # ADMIN role.
        UserService().set_user_role(user.id, "ADMIN")
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    """Return a client that has not yet logged in."""
    return app.test_client()


def _token(client) -> str:
    """Fetch a CSRF token and the session cookie it is bound to."""
    response = client.get("/api/auth/csrf")
    assert response.status_code == 200
    return response.get_json()["csrf_token"]


def _login(client, token: str):
    """Log in with the given CSRF token and return the response."""
    return client.post(
        "/api/auth/login",
        json={"email": "csrf@example.com", "password": "test-password-123"},
        headers={"X-CSRFToken": token},
    )


def test_login_without_token_is_rejected_with_json(client):
    """A login without a CSRF token fails with a JSON 400, not a success."""
    response = client.post(
        "/api/auth/login",
        json={"email": "csrf@example.com", "password": "test-password-123"},
    )
    assert response.status_code == 400
    assert response.is_json
    assert response.get_json()["error"] == "CSRF token missing or invalid."


def test_login_with_wrong_token_is_rejected(client):
    """A token that does not match the session is refused."""
    _token(client)
    response = _login(client, "not-a-real-token")
    assert response.status_code == 400


def test_full_flow_with_token_allows_writes(client):
    """Token, login, then a write with the token from the login response succeeds."""
    login = _login(client, _token(client))
    assert login.status_code == 200
    fresh_token = login.get_json()["csrf_token"]

    created = client.post(
        "/api/reagent-types",
        json={"name": "Vector"},
        headers={"X-CSRFToken": fresh_token},
    )
    assert created.status_code == 201


def test_write_without_token_is_rejected_after_login(client):
    """Being logged in does not exempt a write from the CSRF check."""
    login = _login(client, _token(client))
    assert login.status_code == 200

    created = client.post("/api/reagent-types", json={"name": "Vector"})
    assert created.status_code == 400
    assert created.get_json()["error"] == "CSRF token missing or invalid."


def test_logout_invalidates_the_old_token(client):
    """After logout the token from before login no longer authorizes a login."""
    old_token = _token(client)
    login = _login(client, old_token)
    assert login.status_code == 200
    current_token = login.get_json()["csrf_token"]

    logout = client.post("/api/auth/logout", headers={"X-CSRFToken": current_token})
    assert logout.status_code == 200

    assert _login(client, current_token).status_code == 400


def test_health_and_token_endpoint_need_no_session(client):
    """The health check and token endpoint are reachable without a session."""
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/auth/csrf").status_code == 200


def test_web_login_without_token_is_rejected_with_html(client):
    """A web form post without a CSRF token gets the rendered 400 page."""
    response = client.post(
        "/login",
        data={"email": "csrf@example.com", "password": "test-password-123"},
    )
    assert response.status_code == 400
    assert response.content_type.startswith("text/html")
    assert b"Bad request" in response.data


def test_web_login_with_form_token_succeeds(client):
    """The hidden token of the login form authorizes the form post."""
    import re

    form = client.get("/login")
    match = re.search(r'name="csrf_token" value="([^"]+)"', form.get_data(as_text=True))
    assert match is not None

    response = client.post(
        "/login",
        data={
            "email": "csrf@example.com",
            "password": "test-password-123",
            "csrf_token": match.group(1),
        },
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/reagents")


def test_create_user_command_creates_a_usable_account(app):
    """The create-user command creates an account that can log in."""
    runner = app.test_cli_runner()
    result = runner.invoke(
        args=["create-user", "cli@example.com"],
        input="cli-password-123\ncli-password-123\n",
    )
    assert result.exit_code == 0, result.output
    assert "Created user cli@example.com." in result.output

    with app.app_context():
        assert UserService().authenticate("cli@example.com", "cli-password-123") is not None


def test_create_user_command_with_admin_role(app):
    """The --admin flag grants the role that unlocks user administration."""
    runner = app.test_cli_runner()
    result = runner.invoke(
        args=["create-user", "admin-cli@example.com", "--admin"],
        input="cli-password-123\ncli-password-123\n",
    )
    assert result.exit_code == 0, result.output

    with app.app_context():
        user = UserService().get_user_by_email("admin-cli@example.com")
        assert UserService().is_admin(user.id)


def test_set_user_role_command(app):
    """The role command changes a role and rejects an unknown one."""
    runner = app.test_cli_runner()
    granted = runner.invoke(args=["set-user-role", "csrf@example.com", "ADMIN"])
    assert granted.exit_code == 0, granted.output

    with app.app_context():
        assert UserService().is_admin(UserService().get_user_by_email("csrf@example.com").id)

    refused = runner.invoke(args=["set-user-role", "csrf@example.com", "SUPERUSER"])
    assert refused.exit_code != 0


def test_create_user_command_rejects_duplicate_email(app):
    """The command exits non-zero when the email is already registered."""
    runner = app.test_cli_runner()
    result = runner.invoke(
        args=["create-user", "csrf@example.com"],
        input="another-password-1\nanother-password-1\n",
    )
    assert result.exit_code != 0
    assert "already exists" in result.output


def test_create_user_command_rejects_short_password(app):
    """The command exits non-zero when the password is under eight characters."""
    runner = app.test_cli_runner()
    result = runner.invoke(
        args=["create-user", "short@example.com"],
        input="short\nshort\n",
    )
    assert result.exit_code != 0
    assert "at least 8 characters" in result.output
