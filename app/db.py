"""SQLAlchemy database handle for ReagentVault.

Role: exposes the shared :class:`flask_sqlalchemy.SQLAlchemy` handle that the
models, services, and API layers bind to an application instance.

Direction of control: the handle is constructed empty here and initialized
against an application in :func:`app.create_app`.

Known gaps: no application teardown hook disposes the engine yet.
"""

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
