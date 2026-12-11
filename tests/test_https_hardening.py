"""Tests for the production HTTPS, HSTS, and proxy settings."""

import pytest
from werkzeug.middleware.proxy_fix import ProxyFix

from app import create_app
from app.config import TestingConfig


class ProductionConfig(TestingConfig):
    """Production configuration with a supplied secret."""

    ENVIRONMENT = "production"
    SECRET_KEY = "a-real-production-secret-value"


@pytest.fixture()
def production_app():
    """Create an application configured as production."""
    return create_app(config_object=ProductionConfig)


def test_production_redirects_http_to_https(production_app):
    """A plain HTTP request is permanently redirected to HTTPS."""
    response = production_app.test_client().get("/login", base_url="http://localhost")
    assert response.status_code == 308
    assert response.headers["Location"].startswith("https://")


def test_production_accepts_forwarded_https(production_app):
    """The proxy's X-Forwarded-Proto header marks an HTTP request secure."""
    response = production_app.test_client().get(
        "/login",
        base_url="http://localhost",
        headers={"X-Forwarded-Proto": "https"},
    )
    assert response.status_code == 200


def test_production_sets_hsts_only_over_https(production_app):
    """HSTS is sent on forwarded HTTPS responses and not on the redirect."""
    client = production_app.test_client()

    secure = client.get("/login", headers={"X-Forwarded-Proto": "https"})
    assert "Strict-Transport-Security" in secure.headers
    assert "max-age=31536000" in secure.headers["Strict-Transport-Security"]

    redirect_response = client.get("/login", base_url="http://localhost")
    assert "Strict-Transport-Security" not in redirect_response.headers


def test_development_sets_no_hsts():
    """The testing environment sends no HSTS header."""
    response = create_app(config_object=TestingConfig).test_client().get("/login")
    assert "Strict-Transport-Security" not in response.headers


def test_only_production_trusts_the_proxy(production_app):
    """ProxyFix wraps the production app, and not the test app."""
    assert isinstance(production_app.wsgi_app, ProxyFix)
    assert not isinstance(create_app(config_object=TestingConfig).wsgi_app, ProxyFix)
