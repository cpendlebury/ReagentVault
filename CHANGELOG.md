# Changelog

All notable changes to ReagentVault are documented in this file. The format is
based on Keep a Changelog, and versions follow Semantic Versioning.

## [0.1.0] - 2027-01-02

First tagged release: a working lab reagent manager with a web interface, JSON
API, production packaging, and a first-run setup wizard.

### Highlights

- Reagent-centric records: reagent types, reagents, chemical safety records,
  containers, wells, and preps, with lab and project scoping and READ/WRITE/ADMIN
  membership.
- Sequences, features, oligos, and maps: stored sequences and features with
  Biopython-backed DNA/RNA/protein properties, assembly preview, restriction
  analysis, GenBank/FASTA export, oligo profiles, primer maps, reading frames,
  and PDF vector maps.
- Web interface built with Flask, Jinja, Pico.css, HTMX, and Alpine.js, plus a
  project-scoped JSON API sharing the same services, sessions, and project
  scoping.
- Accounts and access control: login and logout, session authentication, CSRF
  protection, login rate limiting, ADMIN user administration, and the
  `create-user` CLI command.
- Operations: Alembic migrations (baseline, lab/project scoping, membership,
  and shared login-attempt storage), SQLite persistence, Gunicorn configuration,
  and a Caddy reverse proxy providing TLS, HTTPS redirect, and HSTS.
- Deployment: Dockerfile and Compose stack (application and Caddy), named volumes
  for the database and Caddy state, health checks, log rotation, and the
  interactive `./setup.sh` wizard for `.env`, stack startup, and the first admin
  account.
- Container image: `ghcr.io/cpendlebury/reagentvault` (`0.1.0` and `latest` for
  `linux/amd64`), published by GitHub Actions on version tags. `./setup.sh
  --image` pulls it instead of building locally.

### Installation

#### Docker (recommended)

Requirements: Docker Engine with the Compose v2 plugin, a source checkout, and
ports 80 and 443 free. The application image can be built from the checkout, or
pulled from GitHub Container Registry.

```bash
git clone https://github.com/cpendlebury/ReagentVault.git
cd ReagentVault
./setup.sh           # build the application image locally
./setup.sh --image   # pull ghcr.io/cpendlebury/reagentvault:0.1.0 instead
```

The wizard generates a session secret, asks for the hostname (`localhost` for a
local trial, or a public name whose DNS points at the server), starts the stack,
and creates the first administrator account. It prints the URL to open. See
`README.md` and `docs/configuration.md` for details and manual steps.

#### Local development

Requires Python 3.13.

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
alembic upgrade head
flask --app app create-user you@example.com --admin
flask --app app run --port 5001
```

For a production-style host install, see `docs/configuration.md` for the
environment variables and Gunicorn/Caddy steps.

### Compatibility and reproducibility

- Python 3.13 (release image uses Python 3.13.18).
- `constraints.txt` pins the exact runtime and test packages verified for this
  release; `requirements.txt` keeps the supported version ranges.
- Base images are pinned by digest in `Dockerfile` and `compose.yaml`
  (`python:3.13-slim` to Python 3.13.18, `caddy:2` to Caddy 2.11.9).
- Database schema: Alembic head `fc4ca7270e77`. The application container
  applies migrations automatically on start.
- Verified with 385 automated tests. CI runs the test suite and a Docker smoke
  test covering the image build, migration head, app health check, Caddy
  HTTPS/HSTS, HTTP-to-HTTPS redirect, login page, and a vendored frontend asset.

### Known limitations

- No audit trail for writes, membership changes, or role changes (medium risk).
- Login rate-limit counters are best effort under concurrency; parallel failed
  logins can exceed the limit.
- No record-level sharing: everyone with READ access to a project sees all of
  that project's records.
- Password policy enforces only a minimum length of 8 characters. Bearer-token
  authentication is not implemented; API clients use the session and CSRF flow.
- Scientific parity with legacy OpenFreezer output has not been tested; see
  `docs/science.md`.
- The SQLite database and Caddy certificates live in named Docker volumes; back
  them up while the stack is stopped. Restore is not automated.
- For public hostnames, DNS must point at the server before Caddy can obtain a
  certificate. `localhost` uses a self-signed local CA and shows a browser
  warning until that CA is trusted.

### Security

Implemented controls, open risks, and accepted release-scope limitations are
recorded in `docs/security.md`.

[0.1.0]: https://github.com/cpendlebury/ReagentVault/releases/tag/v0.1.0
