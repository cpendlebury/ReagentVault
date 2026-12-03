# ReagentVault JSON API

All endpoints live under `/api`. Request and response bodies are JSON.

## Current status

**Write requests (POST, PUT, DELETE) cannot succeed from a real client yet.**
CSRF protection is enabled, but no endpoint issues a CSRF token. Even
`POST /api/auth/login` returns `400` without one, so a client cannot log in,
and so cannot reach any protected endpoint. The test suite passes only because
`TestingConfig` disables CSRF. See `docs/security.md`, defect S1.

Read requests (GET) work once a session exists. A session can currently be
created only by the test suite, because no command or endpoint creates a user
outside of tests. See defect S2.

## Conventions

| Item | Behaviour |
|---|---|
| Content type | Request bodies are JSON. Responses are `application/json`, except for CSRF failures and unhandled errors (see Errors). |
| Single record | `{"item": {...}}` |
| Collection | `{"items": [...]}` |
| Login | `{"user": {...}}` |
| Error | `{"error": "message"}` |
| Delete | Empty body with `204`. |
| Timestamps | ISO-8601 strings in UTC. |
| Authentication | Session cookie set by `POST /api/auth/login`. Every `/api` path except `/api/health` and `/api/auth/*` requires it. |

## Errors

| Status | Meaning |
|---|---|
| `400` | Validation failed, or a uniqueness or in-use rule was violated. The `error` field describes which. |
| `401` | No authenticated session. The body is `{"error": "Authentication required."}`, or `{"error": "Not authenticated."}` from `/api/auth/me`. |
| `404` | Record not found, or an unknown route. |
| `400` (HTML) | CSRF token missing or invalid. The body is HTML, not JSON. |
| `500` (HTML) | Unhandled exception. See defect A3 for inputs known to cause this. |

## Health

### `GET /api/health`

No authentication required.

```json
{"status": "ok"}
```

## Authentication

### `POST /api/auth/login`

Body: `{"email": "...", "password": "..."}`

- `200` with `{"user": {...}}` and a session cookie on success.
- `401` with `{"error": "Invalid email or password."}` on failure.
- Currently returns `400` (CSRF) for every client, because no token can be
  supplied. See S1.

Emails are compared case-insensitively.

### `POST /api/auth/logout`

Clears the session. Returns `200` with `{"status": "ok"}`. No authentication
required.

### `GET /api/auth/me`

- `200` with `{"user": {...}}` when a valid session exists.
- `401` with `{"error": "Not authenticated."}` otherwise.

The user object is `{"id", "email", "created_at", "updated_at"}`. The password
hash is never returned.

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

Fields: `id`, `name`, `reagent_type_id`, `status`, `description`, `source`,
`restrictions`, `properties`, `created_at`, `updated_at`.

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
| GET | `/api/reagents/{id}/chemicals` | `200` | Returns `{"items": []}` for an unknown reagent id. See defect A4. |
| POST | `/api/reagents/{id}/chemicals` | `201` | Body: `name` (required, at most 255 characters), `cas_number`, `msds_url`, `hazard_class`, `notes`. `404` if the reagent is absent. |
| DELETE | `/api/reagents/{id}/chemicals/{chemical_id}` | `204` | Does not check that the chemical belongs to the reagent in the path. See defect A1. |

## Chemical records (standalone)

Fields: `id`, `reagent_id`, `name`, `cas_number`, `msds_url`, `hazard_class`, `notes`.

| Method | Path | Success | Notes |
|---|---|---|---|
| GET | `/api/chemicals` | `200` | Optional query parameter `reagent_id`. |
| POST | `/api/chemicals` | `201` | Body must include `reagent_id`. `404` if that reagent is absent. |
| GET | `/api/chemicals/{id}` | `200` | `404` if absent. |
| DELETE | `/api/chemicals/{id}` | `204` | `404` if absent. |

## Containers

Fields: `id`, `type`, `size`, `rows`, `cols`, `num_wells`, `name`,
`description`, `status`, `properties`, `created_at`, `updated_at`.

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
| GET | `/api/containers/{id}/wells` | `200` | Ordered by id. Returns empty for an unknown container. |
| POST | `/api/containers/{id}/wells` | `201` | Body: `row_num` and `col`, both at least 1. `row_char` is derived: 1 is `A`, 26 is `Z`, 27 is `AA`. `400` on a duplicate position; `404` if the container is absent. |
| DELETE | `/api/containers/{id}/wells/{well_id}` | `204` | Does not check that the well belongs to the container in the path. See defect A2. |

## Preps

Fields: `id`, `name`, `reagent_id`, `well_id`, `status`, `properties`,
`created_at`, `updated_at`.

| Method | Path | Success | Notes |
|---|---|---|---|
| GET | `/api/preps` | `200` | Query parameters: `reagent_id`, `well_id` (integers). |
| POST | `/api/preps` | `201` | Body: `name` (required, at most 255 characters), `reagent_id`, `well_id`, `status`, `properties`. `404` if a referenced reagent or well does not exist. |
| GET | `/api/preps/{id}` | `200` | `404` if absent. |
| PUT | `/api/preps/{id}` | `200` | Partial update. References are not checked on update. See defect A6. |
| DELETE | `/api/preps/{id}` | `204` | `404` if absent. |

## Known defects

These are verified against the running code. Each needs a fix and a test.

| ID | Defect | Effect |
|---|---|---|
| S1 | CSRF token is required for POST, but no endpoint issues one. | No client can log in or write data. |
| S2 | No command or endpoint creates a user outside the test suite. | With S1, no client can obtain a session. |
| A1 | `DELETE /api/reagents/{id}/chemicals/{chemical_id}` ignores the reagent id. | A chemical can be deleted through the wrong reagent's path (verified: `204`). |
| A2 | `DELETE /api/containers/{id}/wells/{well_id}` ignores the container id. | A well can be deleted through the wrong container's path (verified: `204`). |
| A3 | Missing or non-integer `row_num`, `col`, `rows`, or `cols` raise `TypeError`. | `500` with an HTML body instead of `400` (verified for missing `row_num` and string `rows`). |
| A4 | Nested chemical list does not check that the reagent exists. | `GET /api/reagents/999/chemicals` returns `200` with an empty list (verified). |
| A5 | Container update recomputes `num_wells` only when both `rows` and `cols` are truthy, and does not validate them. | Stale or invalid well counts are possible after updates. |
| A6 | Prep update does not check referenced reagent or well ids. | A prep can point to a nonexistent reagent or well after an update. |

The reagent and well deletion paths also do not check for preps that refer to
them. The behaviour is not specified and is not tested.
