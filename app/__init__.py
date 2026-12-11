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

import click
from flask import Flask, jsonify, render_template, request, session
from flask_wtf import CSRFProtect
from flask_wtf.csrf import CSRFError

from .api import api
from .config import Configuration
from .db import db
from .services import UserService
from .web import web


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
    app.register_blueprint(web)

    from flask_wtf import CSRFProtect

    from flask_wtf import CSRFProtect

    csrf = CSRFProtect()
    csrf.init_app(app)

    @app.context_processor
    def inject_current_user():
        """Expose the signed-in user and role to every rendered template.

        :return: dictionary with current_user and current_role; both are None
            or absent values when no user is signed in.
        """
        user = UserService().get_user(session.get("user_id"))
        role = None
        if user is not None:
            role = user.role.role if user.role is not None else "USER"
        return {"current_user": user, "current_role": role}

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

    @app.errorhandler(403)
    def handle_forbidden(error):
        """Map forbidden requests to a JSON or HTML error response.

        :return: JSON body for /api paths, the 403 template otherwise.
        """
        if request.path.startswith("/api/"):
            return jsonify(error="Forbidden."), 403
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def handle_not_found(error):
        """Map absent routes to a JSON or HTML error response.

        The JSON API keeps its JSON envelope; page requests get the rendered
        404 page, so a mistyped record link looks like the rest of the UI.

        :return: JSON body for /api paths, the 404 template otherwise.
        """
        if request.path.startswith("/api/"):
            return jsonify(error="Resource not found."), 404
        return render_template("errors/404.html"), 404

    @app.errorhandler(CSRFError)
    def handle_csrf_error(error):
        """Map a missing or invalid CSRF token to a 400 response.

        API clients must obtain a token from GET /api/auth/csrf and send it in
        the X-CSRFToken header. HTML forms carry the token in a hidden field;
        when it is missing or stale they get a rendered page instead of JSON.

        :return: JSON body ``{"error": "..."}`` for /api paths, the 400 page
            otherwise, with HTTP 400.
        """
        if request.path.startswith("/api/"):
            return jsonify(error="CSRF token missing or invalid."), 400
        return render_template(
            "errors/400.html",
            reason="The form expired or was missing a security token. Go back, reload the page, and try again.",
        ), 400

    @app.cli.command("init-db")
    def init_db():
        """Create the database schema for the configured database URI."""
        with app.app_context():
            db.create_all()
        return "Database schema created."

    @app.cli.command("create-user")
    @click.argument("email")
    @click.option("--admin", is_flag=True, help="Grant the ADMIN role.")
    def create_user(email: str, admin: bool):
        """Create a user account, prompting for the password without echo.

        The password is never accepted as an argument, so it does not appear
        in shell history or the process list. The password must be at least 8
        characters and must be entered twice. With --admin the account can
        manage users from the web UI.

        :failure: exits with a non-zero status when the email is invalid or
            already registered, or when the password is too short.
        """
        password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
        service = UserService()
        try:
            user = service.create_user(email=email, password=password)
            if admin:
                service.set_user_role(user.id, "ADMIN")
        except ValueError as error:
            raise click.ClickException(str(error))
        suffix = " with the ADMIN role" if admin else ""
        click.echo(f"Created user {user.email}{suffix}.")

    @app.cli.command("set-user-role")
    @click.argument("email")
    @click.argument("role")
    def set_user_role(email: str, role: str):
        """Set the role of an existing account (ADMIN or USER).

        :failure: exits with a non-zero status when the user does not exist or
            the role is unknown.
        """
        service = UserService()
        user = service.get_user_by_email(email)
        if user is None:
            raise click.ClickException(f"User '{email}' does not exist.")
        try:
            service.set_user_role(user.id, role)
        except ValueError as error:
            raise click.ClickException(str(error))
        click.echo(f"Set role of {user.email} to {role.strip().upper()}.")

    return app
