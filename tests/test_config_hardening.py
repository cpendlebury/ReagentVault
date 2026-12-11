"""Tests for the environment-dependent security configuration."""

import pytest

from app import create_app
from app.config import DEVELOPMENT_SECRET_KEY, TestingConfig


class ProductionConfig(TestingConfig):
    """Production configuration still holding the development secret."""

    ENVIRONMENT = "production"
    SECRET_KEY = DEVELOPMENT_SECRET_KEY


class ProductionWithKeyConfig(ProductionConfig):
    """Production configuration with a supplied secret."""

    SECRET_KEY = "a-real-production-secret-value"


def test_production_refuses_the_development_secret():
    """The factory refuses to start with the fallback secret in production."""
    with pytest.raises(RuntimeError, match="REAGENTVAULT_SECRET_KEY"):
        create_app(config_object=ProductionConfig)


def test_production_sets_secure_cookies():
    """Production marks the session cookie Secure and keeps the other flags."""
    app = create_app(config_object=ProductionWithKeyConfig)
    assert app.config["SESSION_COOKIE_SECURE"] is True
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"


def test_non_production_keeps_plain_cookies():
    """Development and testing do not set the Secure flag, so localhost works."""
    app = create_app(config_object=TestingConfig)
    assert app.config["SESSION_COOKIE_SECURE"] is False
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
