# ReagentVault application factory.
#
# Role: composition root of the ReagentVault successor service. It builds a
# configured Flask application from the selected configuration class, binds
# the SQLAlchemy database handle, and registers the blueprints that expose
# the JSON API. Security cross-cutting concerns (CSRF protection, API
# authentication enforcement, JSON error mapping) are installed here.
#
# Direction of control: the factory runs once at process construction; HTTP
# requests are then dispatched through the registered blueprints and governed
# by the registered cross-cutting hooks.
#
# Known gaps: no rate limiting is applied, no HTTPS enforcement at the WSGI
# layer is configured, and no user registration endpoint exists yet.

from flask import Flask, jsonify, request, session

from .api import api
from .config import Configuration
from .db import db


def create_app(config_object: str = "app.config.Configuration") -> Flask:
    """Create a configured ReagentVault Flask application.

    :param config_object: import path of the configuration class to bind;
        defaults to :class:`app.config.Configuration`.
    :return: newly constructed Flask application, not yet running.
    :failure: raises if the configuration class cannot be imported or if the
        SQLAlchemy extension cannot be bound to the application.
    """
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_object)

    db.init_app(app)
    app.register_blueprint(api)

    from flask_wtf import CSRFProtect

    csrf = CSRFProtect()
    csrf.init_app(app)

    @app.before_request
    def enforce_api_authentication():
        """Require a session user for API data paths other than health and auth.

        :return: None when access is granted, a JSON 401 response when not.
        """
        if not request.path.startswith("/api/"):
            return None
        if request.path == "/api/health" or request.path.startswith("/api/auth/"):
            return None
        if session.get("user_id") is None:
            return jsonify(error="Authentication required."), 401
        return None

    @app.errorhandler(401)
    def handle_unauthorized(error):
        """Map unauthorized conditions to a JSON error response."""
        return jsonify(error="Authentication required."), 401

    @app.errorhandler(404)
    def handle_not_found(error):
        """Map absent routes to a JSON error response."""
        return jsonify(error="Resource not found."), 404

    @app.cli.command("init-db")
    def init_db():
        """Create the database schema for the configured database URI."""
        with app.app_context():
            db.create_all()
        return "Database schema created."

    return app
