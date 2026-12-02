# ReagentVault application factory.
#
# Role: composition root of the ReagentVault successor service. It builds a
# configured Flask application from the selected configuration class, binds
# the SQLAlchemy database handle, and registers the blueprints that expose
# the JSON API.
#
# Direction of control: the factory runs once at process construction; HTTP
# requests are then dispatched through the registered blueprints.
#
# Known gaps: no HTTP error handlers are registered yet, no additional
# blueprints exist beyond the JSON API, and no WSGI entry point is provided
# yet.

from flask import Flask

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

    @app.cli.command("init-db")
    def init_db():
        """Create the database schema for the configured database URI."""
        with app.app_context():
            db.create_all()
        return "Database schema created."

    return app
