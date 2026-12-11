"""Runtime configuration for the ReagentVault Flask application.

Role: defines the configuration classes consumed by the application factory
in :mod:`app`. Defaults are development-safe; deployment specific values are
supplied through environment variables so that no secrets or instance values
enter version control.

Direction of control: values are read once, when the application is built.

Known gaps: only a base configuration class exists; no per-environment
subclasses (Development, Production) are defined yet.
"""

import os


class Configuration:
    """Base configuration applied to every ReagentVault environment."""

    #: Secret used to sign sessions and CSRF tokens. Supplied via the
    #: ``REAGENTVAULT_SECRET_KEY`` environment variable; a development-only
    #: fallback is present and must never be used outside local development.
    SECRET_KEY = os.environ.get("REAGENTVAULT_SECRET_KEY", "dev-only-insecure-key-change-me")

    #: SQLAlchemy database URI. Defaults to a SQLite database file inside the
    #: Flask instance folder; overridden via ``REAGENTVAULT_DATABASE_URL``.
    SQLALCHEMY_DATABASE_URI = os.environ.get("REAGENTVAULT_DATABASE_URL", "sqlite:///reagentvault.db")

    #: Change tracking is disabled; the service manages persistence directly
    #: through the SQLAlchemy session rather than relying on ORM change events.
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    #: Enables Flask-WTF CSRF protection for state changing API methods.
    WTF_CSRF_ENABLED = True

    #: Failed logins allowed per client address and account inside the window.
    LOGIN_RATE_LIMIT = 5

    #: Failed logins allowed per client address inside the window.
    LOGIN_IP_RATE_LIMIT = 20

    #: Length of the login rate limit window in seconds.
    LOGIN_RATE_WINDOW = 900


class TestingConfig(Configuration):
    """Configuration used by the automated test suite."""

    #: In-memory SQLite database keeps tests isolated from any real data.
    SQLALCHEMY_DATABASE_URI = "sqlite://"

    #: Enables Flask test-mode behaviour such as the test client and relaxed
    #: error handling during assertions.
    TESTING = True

    #: Disables CSRF protection so that the automated test suite may post
    #: JSON payloads without a token.
    WTF_CSRF_ENABLED = False
