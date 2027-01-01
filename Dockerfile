# ReagentVault application image.
#
# Runs the Flask application under Gunicorn. TLS is terminated by the Caddy
# service in compose.yaml, so this image listens on plain HTTP inside the
# compose network only and never publishes its port.

# Base image pinned to the digest verified for v0.1.0 (Python 3.13.18 slim).
FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first, so the layer is reused when only the code changes. The
# constraints file pins the exact versions verified for the release.
COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir --constraint constraints.txt -r requirements.txt

# The SQLite database lives on a volume. /data exists in the image so a named
# volume inherits its ownership for the non-root user. Create the user before
# copying the code so the application files are owned without a chown layer.
RUN useradd --create-home --uid 1000 reagentvault \
    && mkdir -p /data \
    && chown -R reagentvault:reagentvault /data /app

COPY --chown=reagentvault:reagentvault . .

USER reagentvault

ENV REAGENTVAULT_DATABASE_URL=sqlite:////data/reagentvault.db \
    REAGENTVAULT_ENV=production \
    GUNICORN_BIND=0.0.0.0:8000

EXPOSE 8000

# In production the application redirects plain HTTP to HTTPS. The probe sends
# X-Forwarded-Proto: https, as Caddy does, so it gets the 200 health response
# instead of a redirect to a TLS port Gunicorn is not listening on.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; request = urllib.request.Request('http://127.0.0.1:8000/api/health', headers={'X-Forwarded-Proto': 'https'}); urllib.request.urlopen(request, timeout=3)"

ENTRYPOINT ["/app/deploy/docker-entrypoint.sh"]
