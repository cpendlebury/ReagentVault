# ReagentVault JSON API

All endpoints live under `/api`. Request and response bodies are JSON.

## Current status

Clients can now authenticate and write data. Writes require a CSRF token.
The sequence is:

1. `GET /api/auth/csrf` returns a token and sets the session cookie.
2. `POST /api/auth/login` with the token in the `X-CSRFToken` header returns a
   user and a fresh token for the new session.
3. Writes (`POST`, `PUT`, `DELETE`) send the token from the most recent response
   in the `X-CSRFToken` header.

Users are created from the command line with `flask --app app create-user EMAIL`.
See `docs/configuration.md`.

The known defects in the endpoint implementations are listed at the end of
this document.

## Conventions

| Item | Behaviour |
|---|---|
| Content type | Request bodies are JSON. Responses are `application/json`. |
| Single record | `{"item": {...}}` |
| Collection | `{"items": [...]}` |
| Login | `{"user": {...}, "csrf_token": "..."}` |
| Token | `{"csrf_token": "..."}` |
| Error | `{"error": "message"}` |
| Delete | Empty body with `204`. |
| Timestamps | ISO-8601 strings in UTC. |
| Authentication | Session cookie set by `POST /api/auth/login`. Every `/api` path except `/api/health`, `/api/auth/csrf`, and `/api/auth/*` requires it. |
| CSRF | `POST`, `PUT`, and `DELETE` require the token in the `X-CSRFToken` header. The token is bound to the session cookie. |

## Errors

| Status | Meaning |
|---|---|
| `400` | Validation failed, a uniqueness or in-use rule was violated, or the CSRF token is missing or invalid. The `error` field describes which. |
| `401` | No authenticated session. The body is `{"error": "Authentication required."}`, or `{"error": "Not authenticated."}` from `/api/auth/me`. |
| `403` | Authenticated but no active project, or the access level does not allow the write. The body is `{"error": "..."}`. |
| `429` | Too many failed login attempts. The body names the wait in seconds. |
| `404` | Record not found, a record outside the active project, or an unknown route. |
| `500` (HTML) | Unhandled exception. See defect A3 for inputs known to cause this. |

## Health

### `GET /api/health`

No authentication required.

```json
{"status": "ok"}
```

## Authentication

### `GET /api/auth/csrf`

No authentication required. Returns a CSRF token bound to the current session.
The response sets the session cookie, so the client must keep cookies between
requests.

```json
{"csrf_token": "..."}
```

### `POST /api/auth/login`

Headers: `X-CSRFToken` (required, from `GET /api/auth/csrf`).

Body: `{"email": "...", "password": "..."}`

- `200` with `{"user": {...}, "csrf_token": "..."}` and a session cookie on
  success. The returned `csrf_token` is for the new session and must be used
  for subsequent writes.
- `401` with `{"error": "Invalid email or password."}` on failure.
- `429` with `{"error": "Too many login attempts. Try again in N seconds."}`
  when the address and account, or the address alone, exceeded the failure
  limit. The counters are described in `docs/configuration.md`.
- `400` with `{"error": "CSRF token missing or invalid."}` if the header is
  missing or does not match the session.

Emails are compared case-insensitively.

Login clears the session. Any token obtained before login is no longer valid
for the new session.

### `POST /api/auth/logout`

Headers: `X-CSRFToken` (required).

Clears the session and returns `200` with `{"status": "ok"}`. The token used
for logout is no longer valid afterwards. Fetch a new token from
`GET /api/auth/csrf` before logging in again.

### `GET /api/auth/me`

- `200` with `{"user": {...}}` when a valid session exists.
- `401` with `{"error": "Not authenticated."}` otherwise.

The user object is `{"id", "email", "role", "created_at", "updated_at"}`, with
`role` either `ADMIN` or `USER`. The password hash is never returned.

## Reagent types

Fields: `id`, `name`, `description`, `status`, `created_at`, `updated_at`.

| Method | Path | Success | Notes |
|---|---|---|---|
| GET | `/api/reagent-types` | `200` | Ordered by id. |
| POST | `/api/reagent-types` | `201` | Body: `name` (required, at most 128 characters, unique case-insensitively), `description`, `status` (default `ACTIVE`). |
| GET | `/api/reagent-types/{id}` | `200` | `404` if absent. |
| PUT | `/api/reagent-types/{id}` | `200` | Partial update of `name`, `description`, `status`. Name rules as for POST. |
| DELETE | `/api/reagent-types/{id}` | `204` | `400` if any reagent refers to the type; `404` if absent. |

## Reagents

Fields: `id`, `name`, `project_id`, `reagent_type_id`, `status`, `description`,
`source`, `restrictions`, `properties`, `created_at`, `updated_at`.

| Method | Path | Success | Notes |
|---|---|---|---|
| GET | `/api/reagents` | `200` | Query parameters: `reagent_type_id` (integer), `q` (case-insensitive substring of the name). |
| POST | `/api/reagents` | `201` | Body: `name` (required, at most 255 characters), `reagent_type_id`, `status`, `description`, `source`, `restrictions`, `properties`. `400` if the type does not exist. |
| GET | `/api/reagents/{id}` | `200` | `404` if absent. |
| PUT | `/api/reagents/{id}` | `200` | Partial update. `reagent_type_id: null` clears the type. `400` for an invalid name or unknown type. |
| DELETE | `/api/reagents/{id}` | `204` | Deletes the reagent and its chemical records. `404` if absent. |

### Chemical records nested under a reagent

| Method | Path | Success | Notes |
|---|---|---|---|
| GET | `/api/reagents/{id}/chemicals` | `200` | `404` for an unknown reagent id. |
| POST | `/api/reagents/{id}/chemicals` | `201` | Body: `name` (required, at most 255 characters), `cas_number`, `msds_url`, `hazard_class`, `notes`. `404` if the reagent is absent. |
| DELETE | `/api/reagents/{id}/chemicals/{chemical_id}` | `204` | Does not check that the chemical belongs to the reagent in the path. See defect A1. |

`msds_url` must be an absolute `http` or `https` URL; any other scheme is refused with `400`, and the web page links only that scheme.

## Chemical records (standalone)

Fields: `id`, `reagent_id`, `name`, `cas_number`, `msds_url`, `hazard_class`, `notes`.

| Method | Path | Success | Notes |
|---|---|---|---|
| GET | `/api/chemicals` | `200` | Optional query parameter `reagent_id`. |
| POST | `/api/chemicals` | `201` | Body must include `reagent_id`. `404` if that reagent is absent. |
| GET | `/api/chemicals/{id}` | `200` | `404` if absent. |
| DELETE | `/api/chemicals/{id}` | `204` | `404` if absent. |

## Sequences

A sequence is stored against one reagent. `sequence_type` is `DNA`, `RNA`, or
`PROTEIN`. `role` distinguishes several sequences of the same type on one
reagent and defaults to `sequence`; it uses the legacy property names, for
example `cdna insert`, `protein translation`, `rna sequence`, and
`protein sequence`. A reagent can hold one sequence per type and role.

Sequence text is normalized on write: whitespace is removed and the text is
upper-cased. The full IUPAC alphabet of the type is accepted, so DNA keeps T
and RNA keeps U, and ambiguity codes are stored. The calculation endpoint may
still refuse an ambiguity code.

Fields: `id`, `reagent_id`, `sequence_type`, `role`, `sequence`, `length`,
`frame`, `start`, `end`, `created_at`, `updated_at`.

| Method | Path | Success | Notes |
|---|---|---|---|
| GET | `/api/reagents/{id}/sequences` | `200` | Ordered by id. `404` if the reagent is absent. |
| POST | `/api/reagents/{id}/sequences` | `201` | Body: `sequence_type` (required), `sequence` (required), `role`, `frame` (1 to 3), `start`, `end`. `400` for invalid input or a duplicate type and role; `404` if the reagent is absent. |
| GET | `/api/sequences/{id}` | `200` | `404` if absent. |
| PUT | `/api/sequences/{id}` | `200` | Partial update of `sequence`, `sequence_type`, `role`, `frame`, `start`, `end`. A type change revalidates the text against the new alphabet. `400` on invalid input or a duplicate type and role; `404` if absent. |
| DELETE | `/api/sequences/{id}` | `204` | `404` if absent. Deleting a reagent deletes its sequences. |
| GET | `/api/sequences/{id}/properties` | `200` | Computed properties, described below. `400` when a calculation refuses the sequence; `404` if absent. |

### Features

A feature annotates a stored sequence. `type` is a taxonomy value for the
sequence type, for example `Promoter`, `Tag`, `5' Cloning Site`, or `5'
Linker`; it is matched case insensitively and stored in the canonical
taxonomy spelling. `name` is the feature value: the enzyme name for a cloning
site, the linker sequence for a linker, `CMV` for a promoter. `start` and `end`
are one based and inclusive, either both `0` when unresolved or both positive
with `start <= end`; `direction` is `forward` or `reverse` and carries
orientation. `descriptor_type` and `descriptor_name` carry the optional
descriptor pair, for example `Tag Position` and `N-terminus`.

Cloning sites and linkers are features with the corresponding type; there is
no separate endpoint for them. RNA features are refused because the legacy
taxonomy defines no RNA feature types. The identical feature cannot be stored
twice on one sequence.

Fields: `id`, `sequence_id`, `type`, `name`, `start`, `end`, `direction`,
`size`, `descriptor_type`, `descriptor_name`, `created_at`, `updated_at`.

| Method | Path | Success | Notes |
|---|---|---|---|
| GET | `/api/sequences/{id}/features` | `200` | Ordered by start position. `404` if the sequence is absent. |
| POST | `/api/sequences/{id}/features` | `201` | Body: `type` (required), `name`, `start`, `end`, `direction`, `descriptor_type`, `descriptor_name`. `400` for invalid input or a duplicate feature; `404` if the sequence is absent. |
| GET | `/api/features/{id}` | `200` | `404` if absent. |
| PUT | `/api/features/{id}` | `200` | Partial update of `type`, `name`, `start`, `end`, `direction`, `descriptor_type`, `descriptor_name`. `400` on invalid input or a duplicate feature; `404` if absent. |
| DELETE | `/api/features/{id}` | `204` | `404` if absent. Deleting a sequence deletes its features. |

### Computed properties

`GET /api/sequences/{id}/properties` recomputes the properties with the
sequence service and returns them with the record identifiers:

```json
{"item": {"id": 1, "reagent_id": 1, "sequence_type": "DNA", "role": "sequence", "length": 16, "properties": {"gc": 62.5, "mw": 4882.21, "tm": 48.5, "tm_nn": 59.48, "reverse_complement": "gcatgcgcatgcgcat"}}}
```

- DNA: `gc`, `mw`, `tm`, `tm_nn` (only for sequences of at least 8 bases), and
  `reverse_complement`.
- RNA: `gc`, `uridine`, `mw`, and `reverse_complement`.
- Protein: `peptide_mass`.

A calculation that refuses the sequence, for example an ambiguous base in GC,
mass, or Tm, returns `400` with the reason in `error`. The `X` residue reports
a peptide mass of `0.0`; other unsupported residues return `400`.

### Assembly preview

These endpoints read the stored sequence, cloning site, and linker features of a vector and run the pure assembly routines. **The assembled sequence is returned and not stored**; saving it as a new sequence is a separate decision.

| Method | Path | Success | Notes |
|---|---|---|---|
| GET | `/api/reagents/{id}/assembly-inputs` | `200` | The DNA sequence, 5' and 3' cloning site names, and 5' and 3' linker sequences. `400` if the reagent has no DNA sequence or a site or linker type occurs more than once; `404` if the reagent is absent. |
| POST | `/api/reagents/{id}/assembly` | `200` | Body: `insert_id` (required, integer), `strategy` (required: `recombination`, `non-recombinant`, or `hybrid`), and optional `five_prime_site`, `three_prime_site`, `five_prime_linker`, `three_prime_linker`, `reverse_insert` (boolean, default `false`). Returns `{"item": {"strategy", "vector_id", "insert_id", "sequence", "length"}}`. `400` when an input is invalid or the construction refuses the molecules; `404` if the vector reagent is absent. |

Site and linker overrides default to the stored features. For `hybrid`, a site is either one enzyme name or a two element array: `[vector side, insert side]` for the 5' site, `[insert side, vector side]` for the 3' site.

### Restriction analysis

All five endpoints need a stored DNA sequence (`404` when the sequence is absent, `400` when it is not DNA).

| Method | Path | Success | Notes |
|---|---|---|---|
| GET | `/api/sequences/{id}/restriction-sites` | `200` | Query parameters: `linear` (boolean, default `true`) and `enzyme` (repeatable or comma separated; the full enzyme set when absent). Returns `{"item": {"sites": {"EcoRI": [6, 19]}, "bands": [...], "linear": true, "length": 24}}`. `400` for an unknown enzyme, an invalid sequence, or a bad boolean. |
| GET | `/api/sequences/{id}/restriction-map` | `200` | Query parameter `enzyme` (at least one). Returns `{"item": {"content": "..."}}`, the legacy band report of a circular vector. |
| GET | `/api/sequences/{id}/restriction-analysis` | `200` | Query parameter `max_cuts` (optional positive integer). Returns `{"item": {"content": "..."}}`, the full Biopython analysis text. |
| GET | `/api/sequences/{id}/export/genbank` | `200` | Returns `{"item": {"format": "genbank", "content": "..."}}`. The reagent name, type, description, and source fill the header; the accession is the reagent identifier; the stored features become the FEATURES block. `400` when the sequence is not DNA. |
| GET | `/api/sequences/{id}/export/fasta` | `200` | Returns `{"item": {"format": "fasta", "content": "..."}}` for a DNA, RNA, or protein sequence. A protein sequence uses its stored frame coordinates for the translated window. |

## Oligo profiles

An oligo is a reagent with a DNA sequence and a 1:1 oligo profile. The profile
carries the legacy display code (`O123`), the protocol (`sequencing` selects it
for the primer map), and the oligo type. The DNA itself is managed through the
sequence endpoints.

Fields: `id`, `reagent_id`, `code`, `display_code` (the code, or `O` plus the
reagent id), `protocol`, `oligo_type`, `created_at`, `updated_at`.

| Method | Path | Success | Notes |
|---|---|---|---|
| GET | `/api/oligos` | `200` | Query parameter `protocol` (case-insensitive filter). |
| GET | `/api/oligos/{id}` | `200` | `404` if absent. |
| GET | `/api/reagents/{id}/oligo` | `200` | `404` if the reagent has no profile. |
| POST | `/api/reagents/{id}/oligo` | `201` | Body: `sequence` (optional DNA text; stored through the sequence store), `code`, `protocol`, `oligo_type`. Without `sequence`, the reagent must already have a DNA sequence with role `sequence`. `400` for invalid input, an existing profile, or a code in use; `404` if the reagent is absent. |
| PUT | `/api/oligos/{id}` | `200` | Partial update of `code`, `protocol`, `oligo_type`. `400` on invalid input or a code in use; `404` if absent. |
| DELETE | `/api/oligos/{id}` | `204` | Deletes the profile only; the reagent and its sequence stay. `404` if absent. |

### Sequencing primer map and oligo map

Both routes read the DNA sequence of the vector reagent and the oligos whose
protocol is `sequencing`. They return `404` for an unknown reagent and `400`
when the vector has no DNA sequence.

| Method | Path | Success | Notes |
|---|---|---|---|
| GET | `/api/reagents/{id}/sequencing-primers` | `200` | `{"item": {"content": "..."}}`, the primer map text with the overlapping vector features and the cDNA bounds when a cDNA feature is stored. |
| GET | `/api/reagents/{id}/oligo-map` | `200` | The drawn oligo map as a PDF document (`application/pdf`), not JSON. |

## Containers

Fields: `id`, `project_id`, `type`, `size`, `rows`, `cols`, `num_wells`,
`name`, `description`, `status`, `properties`, `created_at`, `updated_at`.

| Method | Path | Success | Notes |
|---|---|---|---|
| GET | `/api/containers` | `200` | Ordered by id. |
| POST | `/api/containers` | `201` | Body: `type` (required, at most 128 characters), `size`, `rows`, `cols`, `num_wells`, `name`, `description`, `status`, `properties`. `rows` and `cols` must be at least 1 when supplied. When both are supplied, `num_wells` is computed as `rows * cols`. |
| GET | `/api/containers/{id}` | `200` | `404` if absent. |
| PUT | `/api/containers/{id}` | `200` | Partial update. Changing `rows` or `cols` recomputes `num_wells` only when both are non-zero. See defect A5. |
| DELETE | `/api/containers/{id}` | `204` | `400` if the container still holds wells. |

### Wells

Fields: `id`, `container_id`, `row_num`, `row_char`, `col`.

| Method | Path | Success | Notes |
|---|---|---|---|
| GET | `/api/containers/{id}/wells` | `200` | Ordered by id. `404` for an unknown container. |
| POST | `/api/containers/{id}/wells` | `201` | Body: `row_num` and `col`, both at least 1. `row_char` is derived: 1 is `A`, 26 is `Z`, 27 is `AA`. `400` on a duplicate position; `404` if the container is absent. |
| DELETE | `/api/containers/{id}/wells/{well_id}` | `204` | Does not check that the well belongs to the container in the path. See defect A2. |

## Preps

Fields: `id`, `project_id`, `name`, `reagent_id`, `well_id`, `status`,
`properties`, `created_at`, `updated_at`.

| Method | Path | Success | Notes |
|---|---|---|---|
| GET | `/api/preps` | `200` | Query parameters: `reagent_id`, `well_id` (integers). |
| POST | `/api/preps` | `201` | Body: `name` (required, at most 255 characters), `reagent_id`, `well_id`, `status`, `properties`. `404` if a referenced reagent or well does not exist. |
| GET | `/api/preps/{id}` | `200` | `404` if absent. |
| PUT | `/api/preps/{id}` | `200` | Partial update. `400` if a referenced reagent or well is outside the active project. |
| DELETE | `/api/preps/{id}` | `204` | `404` if absent. |

## Scoping

Records (reagents, containers, preps, and everything owned by them) belong to a project. Every API call runs in the **active project of the session**, and a record outside it returns `404`. Access levels are READ, WRITE, and ADMIN, granted per lab and covering every project of that lab: writes need WRITE or ADMIN, and a global ADMIN bypasses membership. Reagent types are global taxonomy and are not scoped.

The active project is chosen with:

- `GET /api/projects` - the readable projects, each with `lab_name` and the user's `access_level`.
- `POST /api/projects/select` with `{"project_id": N}` - switches the session project; `404` when the project is unreadable.

A user with no project gets `403` on project data routes. Labs, projects, and membership are created and edited in the web UI. Records created through the API are assigned to the active project; `project_id` is not accepted in request bodies.

## Known defects

These are verified against the running code. Each needs a fix and a test.

| ID | Defect | Effect |
|---|---|---|
| A1 | `DELETE /api/reagents/{id}/chemicals/{chemical_id}` ignores the reagent id. | A chemical can be deleted through the wrong reagent's path (verified: `204`). |
| A2 | `DELETE /api/containers/{id}/wells/{well_id}` ignores the container id. | A well can be deleted through the wrong container's path (verified: `204`). |
| A3 | Missing or non-integer `row_num`, `col`, `rows`, or `cols` raise `TypeError`. | `500` with an HTML body instead of `400` (verified for missing `row_num` and string `rows`). |
| A5 | Container update recomputes `num_wells` only when both `rows` and `cols` are truthy, and does not validate them. | Stale or invalid well counts are possible after updates. |

Resolved: A4 (the record scope guard returns `404` for an unknown parent) and
A6 (prep create and update validate references in both the API and web
routes).

Resolved in the CSRF and CLI change: the blocking defects S1 (no token source)
and S2 (no way to create a user), and the non-JSON CSRF failure response.

The reagent and well deletion paths also do not check for preps that refer to
them. The behaviour is not specified and is not tested.
