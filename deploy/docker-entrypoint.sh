#!/bin/sh
# ReagentVault container entrypoint.
#
# Applies the database migrations to the mounted volume, then starts Gunicorn.
# One application container is assumed: several replicas would race on the
# migration.

set -e

alembic upgrade head
exec gunicorn --config deploy/gunicorn.conf.py 'app:create_app()'
