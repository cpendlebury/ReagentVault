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
from flask import Flask, g, jsonify, redirect, render_template, request, session
from flask_wtf import CSRFProtect
from flask_wtf.csrf import CSRFError
from werkzeug.middleware.proxy_fix import ProxyFix

from .api import api
from .config import DEVELOPMENT_SECRET_KEY, Configuration
from .db import db
from .services import AccessService, UserService
from .services.login_rate_limiter import DatabaseLoginAttemptStore, LoginRateLimiter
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

    # In production the session secret must be supplied, and the cookie is
    # only marked Secure where HTTPS is actually served.
    if app.config["ENVIRONMENT"] == "production" and app.config["SECRET_KEY"] == DEVELOPMENT_SECRET_KEY:
        raise RuntimeError(
            "REAGENTVAULT_SECRET_KEY must be set when REAGENTVAULT_ENV is production."
        )
    app.config["SESSION_COOKIE_SECURE"] = app.config["ENVIRONMENT"] == "production"
    app.config["PREFERRED_URL_SCHEME"] = "https" if app.config["ENVIRONMENT"] == "production" else "http"

    # Behind the TLS-terminating reverse proxy the client address and the
    # scheme arrive in X-Forwarded-* headers. One hop is trusted, matching the
    # single proxy the deployment guide describes. This keeps the login rate
    # limiter keyed by the client address rather than the proxy's.
    if app.config["ENVIRONMENT"] == "production":
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)

    # Login throttling lives on the application, and its attempts are stored
    # in the shared database so every worker sees one window. The two
    # limiters share the store and the window length.
    login_store = DatabaseLoginAttemptStore()
    app.extensions["login_pair_limiter"] = LoginRateLimiter(
        max_attempts=app.config["LOGIN_RATE_LIMIT"],
        window_seconds=app.config["LOGIN_RATE_WINDOW"],
        store=login_store,
    )
    app.extensions["login_ip_limiter"] = LoginRateLimiter(
        max_attempts=app.config["LOGIN_IP_RATE_LIMIT"],
        window_seconds=app.config["LOGIN_RATE_WINDOW"],
        store=login_store,
    )

    app.register_blueprint(api)
    app.register_blueprint(web)

    csrf = CSRFProtect()
    csrf.init_app(app)

    @app.before_request
    def enforce_https():
        """Redirect plain HTTP to HTTPS in production.

        The reverse proxy normally does this first. The application repeats it
        so a misconfigured proxy cannot serve the lab over plain HTTP. The
        check uses the forwarded scheme through ProxyFix.

        :return: None when the request is secure or the environment is not
            production, a permanent redirect to the HTTPS URL otherwise.
        """
        if app.config["ENVIRONMENT"] != "production":
            return None
        if request.is_secure:
            return None
        return redirect(request.url.replace("http://", "https://", 1), code=308)

    @app.after_request
    def add_security_headers(response):
        """Add HSTS to HTTPS responses in production.

        :param response: response about to be sent.
        :return: the response, with Strict-Transport-Security when the
            environment is production and the request came over HTTPS.
        """
        if app.config["ENVIRONMENT"] == "production" and request.is_secure:
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response

    @app.before_request
    def resolve_scope():
        """Resolve the signed-in user, role, and active project for a request.

        The active project comes from the session and falls back to the first
        project the user can read. It is stored on ``flask.g`` so routes and
        the template context share one lookup.

        :return: None; the resolved values are attached to ``flask.g``.
        """
        g.current_user = None
        g.current_role = None
        g.current_project = None
        g.current_access = None
        g.readable_projects = []

        user = UserService().get_user(session.get("user_id"))
        if user is None:
            return None

        g.current_user = user
        g.current_role = user.role.role if user.role is not None else "USER"

        access_service = AccessService()
        projects = access_service.readable_projects(user.id)
        g.readable_projects = projects
        if projects:
            project = next((item for item in projects if item.id == session.get("project_id")), None)
            if project is None:
                project = projects[0]
                session["project_id"] = project.id
            g.current_project = project
            g.current_access = access_service.access_level(user.id, project.id)
        return None

    @app.context_processor
    def inject_scope():
        """Expose the request scope to every rendered template.

        :return: dictionary with the current user, role, project, access level,
            and readable projects; empty values when no user is signed in.
        """
        return {
            "current_user": g.get("current_user"),
            "current_role": g.get("current_role"),
            "current_project": g.get("current_project"),
            "current_access": g.get("current_access"),
            "readable_projects": g.get("readable_projects", []),
            # Templates use this to hide write controls from READ users; the
            # server still enforces the same rule.
            "can_write": g.get("current_access") in ("WRITE", "ADMIN"),
        }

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

    @app.template_filter("http_url")
    def http_url(value):
        """Return a value only when it is an absolute http(s) URL.

        The service already refuses other schemes, and this second check keeps
        a legacy or hand-edited value from becoming a clickable link.

        :param value: stored URL text, or None.
        :return: the trimmed URL for an http or https scheme, otherwise an
            empty string.
        """
        cleaned = str(value or "").strip()
        if cleaned.lower().startswith(("http://", "https://")):
            return cleaned
        return ""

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
