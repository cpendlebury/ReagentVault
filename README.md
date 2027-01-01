# ReagentVault

**ReagentVault** is a modern, lightweight successor to OpenFreezer, the reagent information
management system described in Olhovsky et al., "OpenFreezer: a reagent
information management software system," *Nature Methods* 8, 612–613 (2011),
doi:10.1038/nmeth.1658. OpenFreezer was abandoned. ReagentVault is a lighter,
reagent-centric rewrite that reuses OpenFreezer's domain logic where that logic
is sound.

- **Stack:** Python 3.13, Flask 3, SQLAlchemy with Alembic migrations, SQLite,
  Biopython 1.88. The web interface uses Jinja, Pico.css, HTMX, and Alpine.js,
  all vendored.
- **Interfaces:** a web interface at `/` for people, and a JSON API under
  `/api` for scripts. Both share the same services, sessions, and project
  scoping.
- **License:** GNU General Public License v3.0. See `LICENSE`.
- **Release:** [v0.1.0](https://github.com/cpendlebury/ReagentVault/releases/tag/v0.1.0),
  with a published container image at `ghcr.io/cpendlebury/reagentvault:0.1.0`.
- **Status:** Working for a lab, with the caveats below. The reverse proxy,
  HTTPS/HSTS, and the container stack are configured in `deploy/` and
  `compose.yaml`. See "Known limitations" for the remaining design gaps.

## Status at a glance

| Area | State |
|---|---|
| Application scaffold, configuration, health endpoint | Done |
| Authentication: login, logout, session guard, `next` after login | Done |
| CSRF protection | Done: API token from `GET /api/auth/csrf` in `X-CSRFToken`; forms carry a hidden field |
| Login rate limiting | Done: per address and per account, counters in the shared database |
| Session cookie and production secret | Done: `HttpOnly`, `SameSite=Lax`, `Secure` in production; the factory refuses the development secret in production |
| User accounts | Done: `create-user` command; ADMIN-gated user pages in the web UI |
| Labs, projects, and membership | Done: READ, WRITE, and ADMIN per lab; project switcher; scoping on both surfaces |
| Reagent types, reagents, chemical safety records | Done, with MSDS links restricted to http and https |
| Containers, wells, preps | Done |
| Stored sequences, features, and computed properties | Done: sequence and feature CRUD, DNA/RNA/protein properties, assembly preview, restriction analysis, GenBank and FASTA export |
| Oligo profiles, primer map, oligo map | Done |
| Reading frames, splice ORFs, vector map drawing | Done in the web UI and as pure functions; `drawMap2` is not ported (unused in the legacy code) |
| Web frontend | Done for the current scope; see `docs/frontend.md` for every page and its known gaps |
| Database migrations | Done: Alembic, with a baseline and a reversible scoping migration |
| Scientific parity with legacy OpenFreezer output | Not yet tested; see `docs/science.md` |
| HTTPS and HSTS | Done: HTTPS redirect and HSTS in production, with Caddy terminating TLS in `deploy/` |
| Docker and deployment packaging | Done: v0.1.0 release, published `ghcr.io` image, `setup.sh` wizard, Dockerfile, and Compose stack (app + Caddy) build and run; health check, migrations, reverse proxy, HTTPS/HSTS, and Gunicorn config verified |

The full checklist of scientific ports is section 13 of the formal plan.

## Quick start

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
alembic upgrade head
flask --app app create-user you@example.com --admin
flask --app app run --port 5001
curl -i http://127.0.0.1:5001/api/health
```

Expect `200` with `{"status":"ok"}`. Then open `http://127.0.0.1:5001/` and log
in. An `--admin` account is a global administrator, so it can use the default
project and create labs and users.

## Docker quick start

With Docker Engine and the Compose v2 plugin installed, run the setup wizard
from the repository root:

```bash
./setup.sh
```

It creates `.env` with a generated secret, asks for the hostname (`localhost`
for a local trial), builds and starts the application and Caddy stack, and
walks through creating the first administrator account. Then open the URL it
prints and log in. Use `./setup.sh --image` to pull the published
`ghcr.io/cpendlebury/reagentvault:0.1.0` image instead of building from source.
Release notes and source archives are on the
[v0.1.0 release page](https://github.com/cpendlebury/ReagentVault/releases/tag/v0.1.0).
Manual Compose steps and deployment notes are in
[docs/configuration.md](docs/configuration.md).

For a production environment without Docker, set these before starting:

```bash
export REAGENTVAULT_ENV=production
export REAGENTVAULT_SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
```

The application refuses to start in production without a real secret key. See
`docs/configuration.md`.

To use the API from a client, follow the sequence in `docs/api.md`: fetch a
CSRF token, log in with it, then send the token from the login response on
each write.

Run the test suite with:

```bash
python3 -m pytest -q
```

The suite has 385 tests, and all pass at this revision.

## Documentation

| Document | Contents |
|---|---|
| [docs/frontend.md](docs/frontend.md) | The web interface: every page, navigation, access rules, common patterns, how it is built, and its known gaps. |
| [docs/api.md](docs/api.md) | Every JSON endpoint with methods, bodies, status codes, the CSRF flow, and project scoping. |
| [docs/architecture.md](docs/architecture.md) | Layers, directory layout, application factory, services, models, migrations, and the legacy mapping. |
| [docs/configuration.md](docs/configuration.md) | Environment variables, database setup and migrations, creating users, running, testing, and deployment status. |
| [docs/security.md](docs/security.md) | Implemented controls, missing controls, open risks, and legacy findings. |
| [docs/science.md](docs/science.md) | Sequence calculations, their conventions, validation rules, verification, and gaps. |
| [docs/development.md](docs/development.md) | Tests, adding features, the comment policy, the git workflow, releasing, and licensing. |
| [GitHub Releases](https://github.com/cpendlebury/ReagentVault/releases) | Tagged releases, source archives, and release notes. |
| [CHANGELOG.md](CHANGELOG.md) | Release notes and version history. |

## Known limitations

No verified implementation defect is open. The limitations below are design
gaps or deployment work. Each is also listed in the document that owns it.

- **Login counters are best effort under concurrency.** Parallel failed logins
  can slip past the limit, because the counts are read and written without an
  atomic increment. See `docs/security.md`.
- **No audit trail** for writes, membership changes, or role changes.
- **Records are visible to everyone in a project** who has READ access. There is
  no record-level sharing.
- **Password policy is minimum length only** (8 characters).
- **No bearer-token authentication**; API clients use the session and CSRF flow.

## Source material

- Olhovsky et al., *Nature Methods* 8, 612–613 (2011), doi:10.1038/nmeth.1658;
  supplementary material doi:10.1038/nmeth.1658.
- The OpenFreezer checkout at `/home/chris/bin/opencodeexperiments/OpenFreezer`,
  including `Technical_Documentation.pdf`, `UNIX_install_instructions.pdf`, and
  `User_Guide.pdf` (v3.2).
- Biopython 1.88 for sequence routines and cross-checks.

## Contributing

See `docs/development.md` for the test conventions, the comment policy, and the
git workflow. The main rules are: keep secrets out of git, update the docs in
the same change as the behaviour, and do not force-push `master`.
