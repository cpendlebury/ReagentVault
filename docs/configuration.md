# ReagentVault configuration, running, and deployment

## Requirements

- Python 3.13 (developed and tested on 3.13.5; the v0.1.0 image uses 3.13.18).
- Runtime packages in `requirements.txt`: Flask 3.1, Flask-SQLAlchemy 3.1,
  SQLAlchemy 2.1, Alembic 1.20, Gunicorn 23, Flask-WTF 1.3, Biopython 1.89, and
  ReportLab 5.2 (for the PDF maps).
- Development and test packages in `requirements-dev.txt`: pytest 9.
- `constraints.txt` pins the exact runtime and test packages verified for
  v0.1.0. The Dockerfile and `requirements-dev.txt` apply it.

## Setup

```bash
cd ReagentVault
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt   # runtime requirements plus test tools
```

Use `pip install -r requirements.txt` for a runtime-only installation.
`.venv/` is gitignored.

## Configuration

Configuration classes are in `app/config.py`. Values come from environment
variables where noted. Nothing secret is stored in the repository.

| Setting | Environment variable | Default | Notes |
|---|---|---|---|
| `ENVIRONMENT` | `REAGENTVAULT_ENV` | `development` | `development`, `testing`, or `production`. Production refuses the development secret and sets the `Secure` session cookie flag. |
| `SECRET_KEY` | `REAGENTVAULT_SECRET_KEY` | `dev-only-insecure-key-change-me` | Signs session cookies and CSRF tokens. The default is for localhost only: with `REAGENTVAULT_ENV=production` the application refuses to start until a real value is set. |
| `SQLALCHEMY_DATABASE_URI` | `REAGENTVAULT_DATABASE_URL` | `sqlite:///reagentvault.db` | A relative SQLite path resolves to the Flask instance folder, which is `instance/` at the repository root. |
| `SQLALCHEMY_TRACK_MODIFICATIONS` | none | `False` | Change tracking is off. |
| `WTF_CSRF_ENABLED` | none | `True` | Enables CSRF protection. Disabled in `TestingConfig`. |
| `LOGIN_RATE_LIMIT` | none | `5` | Failed logins allowed per address and account in the window. |
| `LOGIN_IP_RATE_LIMIT` | none | `20` | Failed logins allowed per address in the window. |
| `LOGIN_RATE_WINDOW` | none | `900` | Length of the login rate limit window, in seconds. |

Failed login timestamps are stored in the `login_attempt` table so every worker
shares one window; expired rows are pruned as new failures are recorded.

`TestingConfig` uses an in-memory SQLite database and disables CSRF. The test
suite uses it.

Generate a session key with:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

Keep the output out of version control. Pass it through the environment, for
example in a systemd unit or a `.env` file that is never committed.

## Creating and upgrading the database

```bash
alembic upgrade head
```

This applies the migrations in `migrations/versions/` to the configured
database, creating it when absent. Run it from the repository root: it reads
`REAGENTVAULT_DATABASE_URL` through the Flask configuration, exactly as the
application does.

A database created before migrations were introduced is marked at the baseline
once and then upgraded:

```bash
alembic stamp 2e376a87e794   # baseline revision; only for a pre-Alembic database
alembic upgrade head
```

`flask --app app init-db` still runs `db.create_all()` and is handy for a
throwaway database, but it bypasses migration bookkeeping. Do not mix it with
Alembic on the same file.

To change the schema, add a revision, review it (SQLite table alterations must
go through batch mode, which `migrations/env.py` enables), and apply it:

```bash
alembic revision --autogenerate -m "describe the change"
alembic upgrade head
```

Never edit a migration that has already been applied to a real database.

## Running the development server

```bash
flask --app app run --port 5001
```

This uses Werkzeug's development server, which is not suitable for production.
The server reads the configuration described above. Debug mode is off by
default.

Check that it runs:

```bash
curl -i http://127.0.0.1:5001/api/health
```

Expect `200` with `{"status":"ok"}`.

## Creating a user

```bash
flask --app app create-user you@example.com
```

The command prompts for the password twice without echoing it. The password
must be at least 8 characters. The email is stored in lower case, and
duplicates are refused. The command must be run by someone with access to the
server and the database.

Do not pass the password as an argument or in a script. Pipe-driven input
echoes in some terminals, so use an interactive shell.

Add `--admin` to grant the ADMIN role, which unlocks the Users pages in the web
UI:

```bash
flask --app app create-user you@example.com --admin
flask --app app set-user-role you@example.com ADMIN   # change an existing account
flask --app app set-user-role you@example.com USER    # remove the role
```

The global ADMIN role can see every lab and project without a membership, and
can create labs and manage users. It is separate from the per-lab access levels
(READ, WRITE, ADMIN); see "Labs, projects, and access" below.

## Labs, projects, and access

Records belong to a project, and projects belong to a lab. Access is granted
per lab. The first migration creates a `Default Lab` and a `Default Project`,
and moves the existing records into them.

A new account has no lab membership, so it sees only the Projects page. To give
someone access:

1. A global ADMIN opens **Labs**, creates a lab, and opens it.
2. In the lab's **Members** section, the ADMIN adds the person by their existing
   email address, at READ, WRITE, or ADMIN.
3. The person signs in and chooses the project from the header switcher.

A lab ADMIN can add members and create projects in their own lab, but cannot
create labs or manage users. Adding a member requires an account that already
exists; create the account first with `create-user`.

## Running the tests

```bash
python3 -m pytest -q
```

The suite uses an in-memory database and needs no configuration. At this
revision it contains 385 tests, and all pass. Most tests run with CSRF disabled
through `TestingConfig`; `tests/test_csrf_and_cli.py` runs the token flow with
CSRF enabled. See `docs/development.md`.

## Deployment

`deploy/` contains the Gunicorn configuration, the container entrypoint, and
the Caddy reverse proxy configuration. `Dockerfile` and `compose.yaml` package
the application and Caddy as two services with persistent volumes for the
SQLite database and Caddy's certificates.

### Steps on the lab server

1. Install the dependencies, including Gunicorn:

   ```bash
   pip install -r requirements.txt
   ```

2. Set the production environment and a real secret, then migrate:

   ```bash
   export REAGENTVAULT_ENV=production
   export REAGENTVAULT_SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
   export REAGENTVAULT_DATABASE_URL=sqlite:////var/lib/reagentvault/reagentvault.db
   alembic upgrade head
   ```

   Keep the secret out of git and shell history in real use; a systemd
   `EnvironmentFile` with restricted permissions is a common choice.

3. Run Gunicorn on localhost only:

   ```bash
   gunicorn --config deploy/gunicorn.conf.py 'app:create_app()'
   ```

   A systemd unit is the usual way to keep it running and to load the
   environment file.

4. Install Caddy and use `deploy/Caddyfile` as its configuration, replacing the
   example hostname. Caddy obtains and renews the certificate, redirects HTTP to
   HTTPS, and proxies to port 8000. The Caddyfile is validated with:

   ```bash
   caddy validate --config deploy/Caddyfile --adapter caddyfile
   ```

5. Allow only ports 80 and 443 through the firewall. Port 8000 stays on
   localhost.

In production the application trusts exactly one proxy hop, so it uses the
client address from `X-Forwarded-For` (for the login limits) and the scheme from
`X-Forwarded-Proto`. It also redirects plain HTTP to HTTPS and sends HSTS on
HTTPS responses, as a second line behind the proxy. The `Secure` session cookie
and the refusal of the development secret are part of the same production
configuration.

Do not expose the development server to a network, and do not run with the
default session key. Back up the SQLite file; copying it while the service is
stopped is the simplest consistent backup.

### Docker Compose

`Dockerfile` and `compose.yaml` run the application under Gunicorn and Caddy as
two services. The application container applies the migrations before starting
Gunicorn, and its health check gates Caddy's start. Only Caddy's ports 80 and
443 are published; Gunicorn is reachable only on the compose network.

Release v0.1.0 is published on the
[GitHub release page](https://github.com/cpendlebury/ReagentVault/releases/tag/v0.1.0),
with `linux/amd64` images at `ghcr.io/cpendlebury/reagentvault` (`0.1.0` and
`latest`).

For a guided first run, use the setup wizard from the repository root:

```bash
./setup.sh
```

The wizard checks Docker and Compose, writes `.env` with mode 600 and a
generated `REAGENTVAULT_SECRET_KEY` plus the hostname you choose (default
`localhost`), runs `docker compose up -d --build`, and then calls
`create-user --admin` inside the app container. It never prints the generated
secret. Re-running it reuses an existing `.env` and can skip account creation.
Run it as your normal user, not with `sudo`.

To pull the published image instead of building from source, use:

```bash
./setup.sh --image
./setup.sh --image ghcr.io/cpendlebury/reagentvault:0.1.0   # explicit reference
```

`.github/workflows/publish-image.yml` publishes `linux/amd64` images to GitHub
Container Registry on `v*` tags and can also be dispatched manually with an
existing tag. It publishes the exact version tag (`0.1.0`) and `latest` for the
image `ghcr.io/cpendlebury/reagentvault`. The v0.1.0 package is public and
pulls without a login; if package access is restricted, run
`docker login ghcr.io` first. `compose.yaml` defaults `REAGENTVAULT_IMAGE` to
the v0.1.0 image, so manual runs can also use
`docker compose pull app && docker compose up -d --no-build`. Set
`REAGENTVAULT_IMAGE` to select another tag. Local builds still tag the app
image with the same default reference.

To do the same steps manually:

```bash
cp deploy/env.example .env      # set REAGENTVAULT_SECRET_KEY and REAGENTVAULT_HOSTNAME
docker compose up -d --build
docker compose ps               # app becomes healthy, caddy starts and runs
docker compose exec app flask --app app create-user you@example.com --admin
```

Both `REAGENTVAULT_SECRET_KEY` and `REAGENTVAULT_HOSTNAME` are required; compose
refuses to start while either is blank, and the production application refuses
the development secret. For a local test, set `REAGENTVAULT_HOSTNAME=localhost`
and Caddy issues a self-signed certificate from its local CA, so browsers warn
until that CA is trusted. For a real deployment, point the hostname's DNS at
the server so Caddy can obtain a certificate.

Open `https://<REAGENTVAULT_HOSTNAME>/`. The SQLite file lives in the
`reagentvault_data` volume and Caddy keeps its certificates in `caddy_data`;
back the first one up while the stack is stopped. The application runs as
UID 1000; if you replace the named volume with a host bind mount, that
directory must be writable by UID 1000.

The image and stack are verified with Docker Engine 26.1 and Docker Compose
2.26: the image builds, the health check passes, migrations run on first start,
Caddy serves the application over HTTPS, and HTTP redirects to HTTPS with HSTS.
The published v0.1.0 image was also verified with `./setup.sh --image`: it
pulled, started, passed the health check, created an admin account, and logged
in.

## Known configuration issues

- `.gitignore` lists `app/instance/`, but the Flask instance folder is
  `instance/` at the repository root. The `*.db` rule still excludes the
  database file, so no data is at risk, but the `app/instance/` entry is stale.
- Changing `REAGENTVAULT_DATABASE_URL` points the application at a different
  file. Alembic does not copy data between databases.
- `flask --app app init-db` creates tables without the `Default Lab` and
  `Default Project` that the migrations create. Use `alembic upgrade head` for
  any database that will hold real records.
- The `.gitignore` entry `app/instance/` does not match the instance folder
  that Flask uses, which is `instance/` at the repository root. The `*.db`
  rule still keeps database files out of git.
