# ReagentVault architecture

ReagentVault is a Flask application backed by SQLite. It exposes a JSON API
under `/api`. This document describes how the code is organized and how the
layers depend on each other. It describes the code as it is now, not the
planned end state.

## Layers

```
HTTP request
    |
app/__init__.py      application factory: config, DB, CSRF, auth guards, error handlers
    |
app/api/*.py         JSON API routes: parse JSON, call services, build responses
app/web/*.py         HTML routes: read forms, call services, render Jinja templates
    |
app/services/*.py    domain rules: validation, orchestration, sequence calculations
    |
app/models/*.py      SQLAlchemy ORM models (persistence)
    |
app/db.py            shared SQLAlchemy handle
```

Dependencies point downward only. Routes call services. Services call models
and the database session. The sequence service is the exception: it is pure
computation with no database access.

## Directory layout

| Path | Role |
|---|---|
| `app/__init__.py` | Application factory `create_app`; installs CSRF, the authentication guard, JSON 401/404 handlers, and the `init-db` CLI command. |
| `app/config.py` | `Configuration` (production base) and `TestingConfig` (in-memory SQLite, CSRF disabled). |
| `app/db.py` | The shared `SQLAlchemy()` instance. Models import `db` from here. |
| `app/scoping.py` | Shared record-to-project resolution used by the API and web scope guards. |
| `app/login_throttle.py` | Shared login rate limit keys and limiter calls for the API and web login routes. |
| `app/api/` | Blueprint `api` at `/api`, with one module per resource group. |
| `app/web/` | Blueprint `web` at `/`, with the login guard, the HTML pages, the write forms for reagents, reagent types, chemicals, containers, wells, preps, sequences, sequence features, and oligo profiles, the restriction, assembly, reading frame, and vector map views, the primer map and oligo map views, and the ADMIN-gated user administration. |
| `app/templates/` | Jinja templates: the base layout, login, reagent pages, and error pages. |
| `app/static/` | Vendored Pico.css, HTMX, and Alpine.js under `vendor/`, plus the application stylesheet. |
| `app/models/` | ORM models: `ReagentType`, `Reagent`, `Chemical`, `Container`, `Well`, `Prep`, `Sequence`, `SequenceFeatureRecord`, `Oligo`, `User`. |
| `app/services/` | `ReagentService`, `LocationService`, `UserService`, `SequenceService`, `SequenceStoreService`, `OligoService`, and the `ProteinSequence` value object. |
| `tests/` | pytest suite: `test_health.py`, `test_auth.py`, `test_csrf_and_cli.py`, `test_reagents_api.py`, `test_locations_api.py`, `test_sequences_api.py`, `test_oligos_api.py`, `test_web_ui.py`, `test_sequence_service.py`. |

## Application factory

`create_app(config_object)` builds the Flask application. It:

1. loads the configuration class;
2. binds the SQLAlchemy handle;
3. registers the `api` and `web` blueprints;
4. enables Flask-WTF `CSRFProtect`;
5. installs a `before_request` hook that requires a session user for every
   `/api/` path except `/api/health` and `/api/auth/*`; the `web` blueprint has
   its own guard that redirects page requests to `/login`;
6. registers JSON handlers for 401 and 404, an HTML 404 page for non-API paths,
   and a CSRF handler that answers JSON for the API and a page for forms;
7. registers the `init-db` CLI command.

## Blueprint registration

`app/api/__init__.py` defines the blueprint and imports each route module for
its side effect of registering routes. A new route module must be added to
the import line there, or its routes will not be registered. This was the
cause of an early bug: importing the package without the route module
produced an app with no routes. `app/web/__init__.py` follows the same pattern
for the HTML pages, and adds a `before_request` guard that redirects
unauthenticated page requests to `/login`. Both blueprints also guard record
routes against the active project, using the shared resolver in
`app/scoping.py`.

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

## Models

All models use integer primary keys and store timestamps in UTC. Relationships
are declared on both sides with `back_populates`.

| Model | Table | Key relationships |
|---|---|---|
| `ReagentType` | `reagent_type` | has many `Reagent` |
| `Reagent` | `reagent` | optional `ReagentType`; has many `Chemical`, `Sequence`, and `Prep` (deleted with the reagent), and one `Oligo` profile |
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
| Authentication | `before_request` hook for the API and `web` guard for pages; session cookie set by `/api/auth/login` or `POST /login` |
| Password storage | `UserService` with Werkzeug `generate_password_hash` |
| CSRF | Flask-WTF `CSRFProtect` in `create_app`; forms carry the token in a hidden field; disabled in `TestingConfig` |
| HTML escaping | Jinja autoescaping of the `.html` templates |
| Project scope | `AccessService` plus the `before_request` guards of the API and web blueprints, both over `app/scoping.py` |
| SQL injection | No raw SQL. All queries go through the SQLAlchemy ORM. |

See `docs/security.md` for the status of each item, including a defect that
currently blocks all POST requests.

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
