# ReagentVault configuration, running, and deployment

## Requirements

- Python 3.13 (the code is developed and tested on 3.13.5).
- The packages in `requirements.txt`: Flask 3.1, Flask-SQLAlchemy 3.1,
  SQLAlchemy 2.0, Alembic 1.13 or later, Flask-WTF 1.2, Biopython 1.88, ReportLab
  5.1 (for the PDF maps), and pytest.

## Setup

```bash
cd ReagentVault
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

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
revision it contains 380 tests, and all pass. Most tests run with CSRF disabled
through `TestingConfig`; `tests/test_csrf_and_cli.py` runs the token flow with
CSRF enabled. See `docs/development.md`.

## Deployment

Deployment is not implemented. The following are planned and are not present in
the repository:

- A Dockerfile and a compose file, planned as workstream 6 in the formal plan.
- A WSGI server such as Gunicorn in front of the application.
- A reverse proxy providing HTTPS and HSTS.
- Persistent storage for the SQLite file, with backups.

Do not expose the development server to a network. Do not run with the default
session key.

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
