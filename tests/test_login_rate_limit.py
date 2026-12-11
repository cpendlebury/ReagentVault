"""Tests for login rate limiting on the JSON API and the web form."""

import pytest

from app import create_app
from app.config import TestingConfig
from app.db import db
from app.models import LoginAttempt
from app.services import UserService
from app.services.login_rate_limiter import DatabaseLoginAttemptStore, LoginRateLimiter

EMAIL = "rate-limit@example.com"
PASSWORD = "test-password-123"


class RateLimitConfig(TestingConfig):
    """Test configuration with small limits so tests need few requests."""

    LOGIN_RATE_LIMIT = 2
    LOGIN_IP_RATE_LIMIT = 4
    LOGIN_RATE_WINDOW = 600


class FakeClock:
    """A clock that only moves when a test moves it."""

    def __init__(self):
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture()
def app():
    """Create an application with small login limits and an in-memory database."""
    app = create_app(config_object=RateLimitConfig)
    with app.app_context():
        db.create_all()
        UserService().create_user(email=EMAIL, password=PASSWORD)
        yield app
        db.session.remove()
        db.drop_all()


# ---------------------------------------------------------------------
# Limiter unit tests
# ---------------------------------------------------------------------


def test_limiter_blocks_and_expires():
    """A key is blocked at the limit and released when the window passes."""
    clock = FakeClock()
    limiter = LoginRateLimiter(max_attempts=2, window_seconds=10, clock=clock)
    key = "address|account"

    assert not limiter.is_blocked(key)
    assert limiter.retry_after(key) == 0

    limiter.record_failure(key)
    assert not limiter.is_blocked(key)

    limiter.record_failure(key)
    assert limiter.is_blocked(key)
    assert 1 <= limiter.retry_after(key) <= 10

    clock.now = 10.5
    assert not limiter.is_blocked(key)
    assert limiter.retry_after(key) == 0


def test_limiter_reset():
    """A reset clears the recorded failures of one key."""
    clock = FakeClock()
    limiter = LoginRateLimiter(max_attempts=1, window_seconds=10, clock=clock)

    limiter.record_failure("k")
    assert limiter.is_blocked("k")

    limiter.reset("k")
    assert not limiter.is_blocked("k")


# ---------------------------------------------------------------------
# Shared database store
# ---------------------------------------------------------------------


def test_database_store_shares_attempts_between_limiters(app):
    """Two limiter instances, as in two workers, share one database window."""
    first = LoginRateLimiter(max_attempts=2, window_seconds=600, store=DatabaseLoginAttemptStore())
    second = LoginRateLimiter(max_attempts=2, window_seconds=600, store=DatabaseLoginAttemptStore())

    first.record_failure("shared-key")
    assert not second.is_blocked("shared-key")

    first.record_failure("shared-key")
    assert second.is_blocked("shared-key")

    second.reset("shared-key")
    assert not first.is_blocked("shared-key")


def test_database_store_prunes_expired_attempts(app):
    """Saving after the window drops the old rows."""
    clock = FakeClock()
    limiter = LoginRateLimiter(
        max_attempts=2,
        window_seconds=10,
        clock=clock,
        store=DatabaseLoginAttemptStore(),
    )

    limiter.record_failure("k")
    limiter.record_failure("k")
    assert limiter.is_blocked("k")

    clock.now = 20
    limiter.record_failure("k")

    remaining = db.session.query(LoginAttempt).filter(LoginAttempt.limiter_key == "k").count()
    assert remaining == 1


# ---------------------------------------------------------------------
# Route tests
# ---------------------------------------------------------------------


def _api_login(client, email: str = EMAIL, password: str = PASSWORD):
    """Post to the JSON login endpoint."""
    return client.post("/api/auth/login", json={"email": email, "password": password})


def test_api_login_is_rate_limited(app):
    """The API refuses a correct password once the account key is blocked."""
    client = app.test_client()
    for _ in range(2):
        assert _api_login(client, password="wrong").status_code == 401

    blocked = _api_login(client)
    assert blocked.status_code == 429
    assert "Too many login attempts" in blocked.get_json()["error"]


def test_api_login_success_resets_the_account_counter(app):
    """A successful login clears the account key."""
    client = app.test_client()
    assert _api_login(client, password="wrong").status_code == 401
    assert _api_login(client).status_code == 200

    assert _api_login(client, password="wrong").status_code == 401
    assert _api_login(client, password="wrong").status_code == 401
    assert _api_login(client).status_code == 429


def test_ip_limit_blocks_across_accounts(app):
    """The address key blocks after failures spread over several accounts."""
    client = app.test_client()
    for index in range(4):
        response = _api_login(client, email=f"user{index}@example.com", password="wrong")
        assert response.status_code == 401

    blocked = _api_login(client, email="fresh@example.com", password="wrong")
    assert blocked.status_code == 429


def test_web_login_is_rate_limited(app):
    """The HTML login form shows the 429 page with the wait message."""
    client = app.test_client()
    for _ in range(2):
        response = client.post("/login", data={"email": EMAIL, "password": "wrong"})
        assert response.status_code == 200

    blocked = client.post("/login", data={"email": EMAIL, "password": PASSWORD})
    assert blocked.status_code == 429
    assert b"Too many login attempts" in blocked.data
