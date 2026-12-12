"""Gunicorn configuration for ReagentVault.

Role: runs the Flask application as a production WSGI server bound to
localhost, behind the TLS-terminating reverse proxy.

Direction of control: Gunicorn imports the application factory through
``app:create_app()``; the proxy is the only client of this socket, so the port
must not be exposed.

Known gaps: the worker count is a starting point for one lab server, not a
tuned value. Adjust it to the machine and the load.
"""

import os

# Localhost on the host; the container sets GUNICORN_BIND=0.0.0.0:8000 so the
# compose network can reach it.
bind = os.environ.get("GUNICORN_BIND", "127.0.0.1:8000")
workers = 2
timeout = 60
accesslog = "-"
errorlog = "-"
