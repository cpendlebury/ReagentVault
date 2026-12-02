"""Health check endpoint for the ReagentVault JSON API.

Role: provides a lightweight liveness probe for container orchestration and
monitoring. Returns a fixed status document and performs no persistence or
dependency checks.

Direction of control: pure presentation; no data access occurs.

Known gaps: no deep dependency or readiness checks are implemented yet, and
the endpoint is unauthenticated.
"""

from flask import jsonify

from . import api


@api.get("/health")
def health():
    """Return the current service health status.

    :return: JSON body ``{"status": "ok"}`` paired with HTTP 200.
    :failure: none; the endpoint always reports healthy while the process is
        able to answer.
    """
    return jsonify(status="ok"), 200
