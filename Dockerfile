# ReagentVault application image.
#
# Runs the Flask application under Gunicorn. TLS is terminated by the Caddy
# service in compose.yaml, so this image listens on plain HTTP inside the
# compose network only and never publishes its port.

FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Dependencies first, so the layer is reused when only the code changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# The SQLite database lives on a volume. /data exists in the image so a named
# volume inherits its ownership for the non-root user.
RUN useradd --create-home --uid 1000 reagentvault \
    && mkdir -p /data \
    && chown -R reagentvault:reagentvault /data /app

USER reagentvault

ENV REAGENTVAULT_DATABASE_URL=sqlite:////data/reagentvault.db \
    REAGENTVAULT_ENV=production \
    GUNICORN_BIND=0.0.0.0:8000

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"

ENTRYPOINT ["/app/deploy/docker-entrypoint.sh"]
