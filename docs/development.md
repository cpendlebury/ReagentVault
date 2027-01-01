# ReagentVault development guide

## Repository layout

```
app/            application code: app/api (JSON), app/web (pages), app/templates,
                app/static, app/services, app/models (see docs/architecture.md)
tests/          pytest suite
docs/           this documentation, including docs/frontend.md for the web interface
migrations/     Alembic revisions and environment
deploy/         Gunicorn configuration, the Caddy reverse proxy example, and
                the container entrypoint
.github/        CI and container-image publishing workflows
Dockerfile      application image
compose.yaml    application and Caddy services
setup.sh        interactive first-run Docker setup wizard
alembic.ini
requirements.txt      runtime Python dependencies
requirements-dev.txt  development and test dependencies
constraints.txt       exact versions verified for the release
CHANGELOG.md    release notes and version history
LICENSE         GNU GPLv3
README.md
```

## Running the tests

```bash
python3 -m pip install -r requirements-dev.txt
python3 -m pytest -q
```

`requirements-dev.txt` includes the runtime requirements and applies
`constraints.txt`, the exact package versions verified for the release.

## Continuous integration

`.github/workflows/ci.yml` runs on pushes to `master`, version tags (`v*`), and
pull requests. One job runs the 385 tests on Python 3.13 with the pinned
constraints and checks shell script syntax. The other builds and starts the
Docker Compose stack as `localhost`, verifies the migration head, HTTPS health
response and HSTS header, the login page and a vendored frontend asset, and the
HTTP-to-HTTPS redirect, then tears the stack down. Both jobs must pass before a
release tag is cut.

`.github/workflows/publish-image.yml` builds and pushes the `linux/amd64` image
to `ghcr.io/<owner>/<repository>` on `v*` tags, tagging the exact version and
`latest`. It can also be dispatched manually with an existing tag input. The
[v0.1.0 release](https://github.com/cpendlebury/ReagentVault/releases/tag/v0.1.0)
is published with its notes from `CHANGELOG.md`.

The suite has 385 tests at this revision. The test files are:

| File | Covers |
|---|---|
| `test_health.py` | Health endpoint. |
| `test_auth.py` | Login, logout, current user, and the authentication guard. |
| `test_csrf_and_cli.py` | The CSRF token flow with CSRF enabled, and the `create-user` command. |
| `test_config_hardening.py` | The production secret refusal and the session cookie flags. |
| `test_https_hardening.py` | The HTTP to HTTPS redirect, forwarded HTTPS, HSTS, and the proxy middleware. |
| `test_reagents_api.py` | Reagent types, reagents, nested and standalone chemical records. |
| `test_locations_api.py` | Containers, wells, preps. |
| `test_sequences_api.py` | Stored sequences and features: CRUD, normalization, IUPAC validation, cascades, coordinates, feature taxonomy, computed DNA/RNA/protein properties, assembly previews, restriction analysis, and GenBank/FASTA exports. |
| `test_oligos_api.py` | Oligo profiles, sequencing oligo selection, the primer map text, and the oligo map PDF. |
| `test_web_ui.py` | Web shell, login guard, login and logout, reagent list filters and pagination, reagent detail, reagent, reagent type, container, well, and prep forms, HTML 404, and output escaping. |
| `test_web_sequences.py` | Sequence and feature web pages: forms, validation, detail properties, the feature editor, exports, restriction, assembly, reading frame, and vector map panels, and guards. |
| `test_web_oligos.py` | Oligo profile web pages, the primer map page, the oligo map PDF, and guards. |
| `test_web_users.py` | ADMIN-gated user administration: list, create, edit, password reset, delete, self-delete refusal, and 403/404 paths. |
| `test_web_scoping.py` | Labs and projects, the project switcher, READ/WRITE/ADMIN access enforcement, and membership administration. |
| `test_api_scoping.py` | JSON API project listing and selection, record visibility, READ/WRITE enforcement, no-project handling, global ADMIN bypass, and prep reference checks. |
| `test_login_rate_limit.py` | Login limiter window and reset, API and web 429 responses, account counter reset on success, the address limit across accounts, and the shared database store with pruning. |
| `test_sequence_service.py` | Sequence calculations, reading frames and splice ORFs, restriction output, vector construction, export content; regression and Biopython cross-checks. |

Most API tests run with CSRF disabled, through `TestingConfig`, so they test
behaviour rather than the token machinery. `test_csrf_and_cli.py` runs the
token flow with CSRF enabled. Keep it: without it, a regression that blocks
real clients would go unnoticed, as defect S1 did.

Fixture lesson: do not hold an application context open across requests in a
test. Flask-WTF caches the generated CSRF token in `flask.g`, which is shared
within one app context. An open context makes a request return a stale token.
The `app` fixture in `test_csrf_and_cli.py` shows the pattern to follow.

## Test conventions

- Each API test module creates an in-memory database through the `app`
  fixture and drops it afterwards.
- The `client` fixture creates a user and logs in. Each module uses a
  different email address.
- Sequence tests are pure and need no fixtures.
- Random sequence tests use a fixed seed, so failures are reproducible.

## Adding a feature

1. Write or update the model in `app/models/` and export it in
   `app/models/__init__.py`. If the table is new or changed, generate an Alembic
   revision (see `docs/configuration.md`) and review it.
2. Add the business rule to a service in `app/services/`. Validate input there
   and raise `ValueError` for invalid input.
3. Add the route in `app/api/`, and import the module in
   `app/api/__init__.py`. Map `ValueError` to `400` and absent records to `404`.
   Record routes need the project scope: keep the record identifier in the URL,
   and check writes against the access level as the existing routes do.
4. For a page, add the route in `app/web/` and the template in
   `app/templates/`, then import the module in `app/web/__init__.py`. The
   checklist is in `docs/frontend.md`, under "Adding a page".
5. Add tests covering success, validation, absence, and access. The web tests
   live in `tests/test_web_*.py`, the API tests in `tests/test_*_api.py`.
6. Update `docs/api.md`, `docs/frontend.md`, or `docs/science.md` in the same
   change, and the README status table if the status of an area changes.

## Comment policy

The project uses a verbose comment policy, adopted from the Barrier Android
Client plan. Summary of the rules:

1. Every hand-written source file starts with a file-level comment stating its
   role, the direction of control, and its known gaps.
2. Public classes and functions have docstrings with units, direction, and
   failure modes. Docstrings do not restate the signature.
3. Comments state invariants, protocol facts, and platform limits, not syntax.
4. Known defects stay commented at the defect until they are fixed.
5. Behaviour changes and comment changes land in the same commit. A stale
   comment is a bug.
6. Comments are complete English sentences. A `TODO` names what it is blocked
   by.
7. Comments must not hide missing behaviour.

One place where the code does not yet meet the policy:

- The route modules have a few short docstrings without failure modes.

## Git workflow

- Default branch: `master`.
- Remote: `origin` at `https://github.com/cpendlebury/ReagentVault.git`.
- Commit messages describe the change in the imperative mood, with a body
  listing the notable points.
- Do not commit `PROMPT.md`. It is a session briefing and is not project
  content. It is untracked locally and is not on GitHub.
- Do not force-push `master` without agreement.

### History notes

The history contains two forced updates to `master`, both made during this
work:

- `76a3c3d` was replaced by `c7fe416`. The earlier commit had accidentally
  included `PROMPT.md`. It was amended and force-pushed without asking.
- `d5b6875` was replaced by `4ab0407`. That commit had also accidentally
  included `PROMPT.md`. It was amended and force-pushed without asking.

No work was lost in either case. The rewritten commits contain the intended
files. Future history changes need explicit agreement first.

## Releasing

1. Update `CHANGELOG.md`: move the changes from `Unreleased` into a dated
   version section and update the version link at the bottom.
2. Commit the release changes, create an annotated `vX.Y.Z` tag, and push the
   commit and tag to `origin`.
3. Wait for the CI and container image publishing workflows to pass. The tag
   push publishes `ghcr.io/<owner>/<repository>` with the exact version and
   `latest` tags.
4. Create the GitHub Release for the tag, using the corresponding
   `CHANGELOG.md` section as the notes, so source archives and release notes sit
   next to the published image.

## Secrets

Secrets never enter git. See `docs/configuration.md` and the secrets section of
`docs/security.md`. Before each commit, check that `git status` does not show
environment files, database files, or instance folders.

## Licensing

The project is licensed under the GNU General Public License v3.0. The text is
in `LICENSE`, with the copyright line `Copyright (C) 2026 Christopher Pendlebury`.
Source files carry no per-file licence header yet. The legacy OpenFreezer code
is also GPLv3.

## Planning documents

The formal plan and session notes live outside the repository, in
`/home/chris/.opencode/plan/`. They are referenced by name only and are not
required to build or run the project. The checklist of scientific ports is
section 13 of `openfreezer-revival.md`.
