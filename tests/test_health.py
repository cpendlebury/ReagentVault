"""Tests for the ReagentVault health check endpoint."""

import pytest

from app import create_app
from app.config import TestingConfig
from app.db import db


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
    """Return a Flask test client bound to the test application."""
    return app.test_client()


def test_health_returns_ok(client):
    """The health endpoint must answer HTTP 200 with an ok status."""
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}
