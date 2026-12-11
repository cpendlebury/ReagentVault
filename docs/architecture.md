# ReagentVault architecture

ReagentVault is a Flask application backed by SQLite. It serves two surfaces
from one set of services: a server-rendered web interface at `/` (see
`docs/frontend.md`) and a JSON API under `/api` (see `docs/api.md`). This
document describes how the code is organized and how the layers depend on each
other. It describes the code as it is now, not the planned end state.

## Layers

```
HTTP request
    |
app/__init__.py      application factory: config, DB, CSRF, rate limiter, cookie flags,
                     auth and scope guards, error handlers, template context
    |
app/api/*.py         JSON API routes: parse JSON, call services, build responses
app/web/*.py         HTML routes: read forms, call services, render Jinja templates
    |
app/services/*.py    domain rules: validation, access decisions, orchestration, calculations
    |
app/models/*.py      SQLAlchemy ORM models (persistence)
    |
app/db.py            shared SQLAlchemy handle
```

Dependencies point downward only. Routes call services. Services call models
and the database session. The sequence service is the exception: it is pure
computation with no database access. The scoping resolver (`app/scoping.py`)
and the throttle helper (`app/login_throttle.py`) sit beside the routes and are
used by both surfaces.

## Directory layout

| Path | Role |
|---|---|
| `app/__init__.py` | Application factory `create_app`. Installs CSRF, the rate limiter, the production secret check and cookie flags, the API authentication guard, the template context and filters, the JSON and HTML error handlers, and the CLI commands. |
| `app/config.py` | `Configuration` (base, read from the environment) and `TestingConfig` (in-memory SQLite, CSRF disabled, `testing` environment). `DEVELOPMENT_SECRET_KEY` is defined here. |
| `app/db.py` | The shared `SQLAlchemy()` instance. Models import `db` from here. |
| `app/scoping.py` | `resolve_record_project`: maps the record identifiers of a request to the project that owns them. Used by the API and web scope guards. `NO_RECORD` marks a route with no record. |
| `app/login_throttle.py` | The login limit keys (per address and account, and per address) and the calls that check, record, and reset failures. Shared by the API and web login routes. |
| `app/api/` | Blueprint `api` at `/api`, with one module per resource group: `auth`, `reagent_types`, `reagents`, `chemicals`, `sequences`, `oligos`, `locations`, `projects`, and `health`. |
| `app/web/` | Blueprint `web` at `/`. Guards in `__init__.py`; route modules `auth`, `reagents`, `reagent_types`, `sequences`, `oligos`, `locations`, `projects`, and `users`; helpers `scope`, `forms`, and `pagination`. |
| `app/templates/` | Jinja templates: `base.html`, `login.html`, `macros.html`, one folder per resource, and `errors/`. HTMX fragments start with an underscore. |
| `app/static/` | Vendored Pico.css, HTMX, and Alpine.js under `vendor/` (see `vendor/README.md` for versions), plus `css/app.css`. |
| `app/models/` | ORM models: `ReagentType`, `Reagent`, `Chemical`, `Lab`, `LabMember`, `Project`, `Container`, `Well`, `Prep`, `Sequence`, `SequenceFeatureRecord`, `Oligo`, `User`, `UserRole`, and `LoginAttempt`. |
| `app/services/` | `ReagentService`, `LocationService`, `UserService`, `AccessService`, `SequenceService`, `SequenceStoreService`, `OligoService`, `LoginRateLimiter` with its stores, and the `ProteinSequence` value object. |
| `migrations/` | Alembic environment and revisions. See "Database migrations". |
| `tests/` | pytest suite. The files are listed in `docs/development.md`. |

## Application factory

`create_app(config_object)` builds the Flask application. It:

1. loads the configuration class;
2. refuses to start when `REAGENTVAULT_ENV` is `production` and the secret key
   is still the development fallback, and sets `SESSION_COOKIE_SECURE` for
   production only;
3. binds the SQLAlchemy handle;
4. creates the login rate limiter on the application, backed by the
   `login_attempt` table, so every worker shares one set of counters;
5. registers the `api` and `web` blueprints;
6. enables Flask-WTF `CSRFProtect`;
7. installs a context processor that exposes `current_user`, `current_role`,
   `current_project`, `current_access`, and `readable_projects` to templates,
   and resolves the active project for each request (the first readable project
   when the session has none, and the session value when it is still readable);
8. installs a `before_request` hook that requires a session user for every
   `/api/` path except `/api/health` and `/api/auth/*`; the `web` blueprint has
   its own guards (login, project, and record scope);
9. registers the `http_url` template filter, which passes only http and https
   addresses to a link;
10. registers JSON handlers for 401, 403, and 404 on `/api` paths, HTML pages
    for the same codes elsewhere, and a CSRF handler that answers JSON for the
    API and the 400 page for forms;
11. registers the CLI commands `init-db`, `create-user`, and `set-user-role`.

## Blueprint registration

`app/api/__init__.py` defines the blueprint and imports each route module for
its side effect of registering routes. A new route module must be added to
the import line there, or its routes will not be registered. This was the
cause of an early bug: importing the package without the route module
produced an app with no routes. `app/web/__init__.py` follows the same pattern
for the HTML pages. Its three `before_request` guards run in order:

1. `require_login` redirects anonymous visitors to `/login`, keeping the
   requested address in `next`.
2. `require_project` sends a signed-in user without an active project to the
   Projects page. A view is exempt when it carries the `project_optional`
   marker, which is set explicitly on each route that needs it.
3. `check_record_scope` returns 404 for a record outside the active project and
   403 for a POST without WRITE access, using the resolver in `app/scoping.py`.

The API blueprint applies the same record scope in its own `before_request`
hook. Both surfaces therefore read one scoping rule.

## Services

Each service is a plain Python class that uses the shared `db.session`.
Services raise `ValueError` for invalid input and return `None` or `False`
for absent records. The API and web layers map these to HTTP status codes.
Services do not build HTTP responses.

| Service | Responsibilities |
|---|---|
| `ReagentService` | Reagent types, reagents, chemical safety records. |
| `LocationService` | Containers, wells, preps. |
| `UserService` | User creation, lookup, credential check, role assignment, and account administration (list, email change, password reset, delete). |
| `SequenceService` | DNA and protein calculations, the sequence feature model, restriction analysis and map output, reading frames and splice ORFs, vector assembly (LoxP, non-recombinant, hybrid, Gateway), primer and oligo content, and GenBank and FASTA content. No database state. |
| `SequenceStoreService` | Stored sequences and features: validation of type, IUPAC alphabet, role, coordinates, and feature taxonomy; persistence; conversion of stored features to `SequenceFeature`; dispatch of a stored sequence to `SequenceService` for its computed properties; assembly inputs; restriction analysis; and GenBank and FASTA export content. |
| `OligoService` | Oligo profiles of reagents, the sequencing oligo selection, the sequencing primer map, and the drawn oligo map PDF. |
| `AccessService` | Labs, projects, lab membership, and access decisions (READ, WRITE, ADMIN); global ADMIN bypass and the default project helper. |
| `LoginRateLimiter` | Fixed-window counting of failed logins per key, with an injectable clock and store. `DatabaseLoginAttemptStore` shares counters between workers; `MemoryLoginAttemptStore` serves tests and single-process runs. Counters are best effort under concurrent writes. |

## Models

All models use integer primary keys and store timestamps in UTC. Relationships
are declared on both sides with `back_populates`.

| Model | Table | Key relationships |
|---|---|---|
| `ReagentType` | `reagent_type` | has many `Reagent` |
| `Reagent` | `reagent` | optional `ReagentType`; has many `Chemical`, `Sequence`, and `Prep`, and one `Oligo` profile. Chemicals, sequences, and the oligo profile are deleted with the reagent; a prep is kept with its reagent cleared |
| `Chemical` | `chemical` | belongs to `Reagent` |
| `Lab` | `lab` | has many `Project` and `LabMember` (deleted with the lab) |
| `LabMember` | `lab_member` | belongs to `Lab` and `User`; carries READ, WRITE, or ADMIN for the whole lab |
| `Project` | `project` | belongs to `Lab`; has many `Reagent`, `Container`, and `Prep` |
| `Container` | `container` | belongs to `Project`; has many `Well` (deleted with the container) |
| `Well` | `well` | belongs to `Container`; has many `Prep` |
| `Prep` | `prep` | belongs to `Project`; optional `Reagent` and `Well` |
| `Sequence` | `sequence` | belongs to `Reagent` (deleted with it); has many `SequenceFeatureRecord` (deleted with it); unique per reagent, type, and role |
| `SequenceFeatureRecord` | `sequence_feature` | belongs to `Sequence` (deleted with it) |
| `Oligo` | `oligo` | belongs to `Reagent` (deleted with it); one profile per reagent |
| `User` | `user` | has one optional `UserRole` (deleted with it) |
| `UserRole` | `user_role` | belongs to `User`; ADMIN or USER, absent means USER |
| `LoginAttempt` | `login_attempt` | none; failed-login timestamps keyed by the throttle keys |

General reagent and container properties are stored in a JSON column named
`properties_json`. Sequence text is not: it has its own table, because it is
long, typed, and annotated. Derived sequence values are computed on demand by
`SequenceService` rather than stored. The API exposes it as `properties`. There is no
type-specific schema yet; see `docs/science.md` for the planned typed reagents.

## Database migrations

The schema is versioned with Alembic. `migrations/env.py` binds Alembic to the
Flask configuration and the model metadata, and enables SQLite batch mode for
table alterations. Revision `2e376a87e794` is the baseline that matches the
schema before migrations were introduced. A new change is generated with
`alembic revision --autogenerate`, reviewed, and applied with
`alembic upgrade head`; see `docs/configuration.md`.

## Security layers

| Concern | Where |
|---|---|
| Authentication | `before_request` hook for the API and `require_login` for pages; session cookie set by `/api/auth/login` or `POST /login` |
| Password storage | `UserService` with Werkzeug `generate_password_hash` |
| Login throttling | `app/login_throttle.py` and `LoginRateLimiter`, used by both login routes; counters in `login_attempt` |
| CSRF | Flask-WTF `CSRFProtect` in `create_app`; forms carry the token in a hidden field; disabled in `TestingConfig` |
| Session cookie | `HttpOnly`, `SameSite=Lax` always, `Secure` in production, set in `create_app` |
| Production configuration | The factory refuses the development secret when `REAGENTVAULT_ENV` is `production` |
| HTML escaping | Jinja autoescaping of the `.html` templates; the `http_url` filter for links |
| Project scope | `AccessService` plus the scope guards of the API and web blueprints, both over `app/scoping.py` |
| SQL injection | No raw SQL. All queries go through the SQLAlchemy ORM. |

See `docs/security.md` for the status of each item and the open risks.

## Legacy mapping

The reagent, location, and sequence logic is ported from OpenFreezer's Python
2 modules in `cgi/`. The mapping is:

| ReagentVault | OpenFreezer source |
|---|---|
| `SequenceService.calculate_gc`, `calculate_mw`, `calculate_tm`, `reverse_complement` | `sequence_handler.py` (`DNAHandler`) |
| `SequenceService.calculate_mw_rna` | `sequence_handler.py` (`RNAHandler.calculateMW_RNA`) |
| `SequenceService.translate`, `translate_all`, `calculate_peptide_mass` | `sequence_handler.py` (`ProteinHandler`) |
| `SequenceService.find_restriction_sites`, `calculate_digest_bands`, `get_restriction_enzyme`, `find_restriction_map_report`, `find_restriction_analysis_text` | `cgi/restriction.py`, `cgi/restriction_map.py` |
| `SequenceService.find_vector_ors`, `find_vector_frames`, `find_vector_frames_report`, `find_splice_orfs`, `find_splice_orf_report` | `cgi/sequence_handler.py` (`findVectorORFs`), `cgi/vector_frames.py` |
| `SequenceService.linker_from_oligo`, `construct_recombination_vector`, `construct_non_recombinant_vector`, `construct_hybrid_vector`, `construct_entry_vector`, `construct_expression_vector` | `cgi/sequence_handler.py` (`DNAHandler`) |
| `SequenceService.find_sequencing_primer_features`, `find_sequencing_primer_map`, `draw_oligo_map` | `cgi/vector_oligos.py`, `cgi/oligos_vector_map.py` |
| `SequenceService.vector_map_arc`, `draw_vector_map_base`, `draw_vector_map_arcs`, `plan_vector_map_labels`, `draw_vector_map_labels`, `draw_vector_map_legend` | `cgi/vector_map.py` (`drawMap`, without `drawMap2`) |
| `SequenceService.find_genbank_content`, `find_fasta_content` | `public/Reagent/Reagent_Output_Class.php` (the legacy backend files are absent) |
| `LocationService` well labelling, container geometry | `well.py`, `container.py` |
| `ReagentType`, `Reagent` | `reagent.py`, `reagent_handler.py` (generic parts only) |
| `Sequence`, `SequenceStoreService` | `Sequences_tbl` and the sequence rows of `ReagentPropList_tbl` |
| `SequenceFeatureRecord` | the feature rows of `ReagentPropList_tbl`, with their category, value, positions, direction, and descriptor |
| `Oligo`, `OligoService` | oligo rows and properties of `Reagents_tbl`/`ReagentPropList_tbl`, and `vector_oligos.py` |
| `Chemical` | chemical fields in `reagent_handler.py` |

Parts of OpenFreezer that are not yet ported are listed in
`docs/science.md` and in the checklist in the formal plan. The vector map drawing:
`drawMap` is ported as geometry, labels, and legend. `drawMap2` is an unused
prototype in the legacy code and is not ported; it could be developed later. Where the legacy code could not run, or
had a defect, the port follows the documented behaviour in `docs/science.md`.
