# ReagentVault security

This document records what is implemented, what is still missing, and what
is currently broken. Read the "Current defects" section first.

## Current defects

| ID | Severity | Description |
|---|---|---|
| S1 | Blocking | CSRF protection is enabled for POST, PUT, and DELETE, but no endpoint issues a CSRF token. Login is itself a POST, so no client can log in. The test suite does not catch this because `TestingConfig` disables CSRF. |
| S2 | Blocking | No user can be created outside the test suite. There is no CLI command and no registration endpoint. |
| S3 | Medium | The development fallback `SECRET_KEY` is used when `REAGENTVAULT_SECRET_KEY` is unset. Sessions signed with it can be forged by anyone who has read this repository. |
| S4 | Medium | Session cookies have no explicit `Secure`, `HttpOnly`, or `SameSite` settings. |
| S5 | Low | No login rate limiting. |

The security status in the earlier progress notes reported CSRF as
"live-verified". That was true only in that the protection is active. It was
not verified that a legitimate client can complete a request. S1 is the
consequence.

## Implemented

| Control | Implementation | Tests |
|---|---|---|
| Password hashing | Werkzeug `generate_password_hash` (salted), stored in `User.password_hash`. | `test_auth.py` |
| Password minimum length | 8 characters, enforced in `UserService.create_user`. | Not yet tested directly. |
| Credential check | `UserService.authenticate`. Failure returns a generic message, so the response does not reveal whether the email exists. | `test_auth.py` |
| Session authentication | Flask session cookie holding `user_id`. Set on login, cleared on logout. | `test_auth.py` |
| API authentication guard | `before_request` hook requires a session for every `/api` path except `/api/health` and `/api/auth/*`. | `test_auth.py` |
| CSRF protection | Flask-WTF `CSRFProtect` enabled in `create_app`. Blocked by S1 in practice. | Disabled in tests. |
| SQL injection | No raw SQL. Queries use the SQLAlchemy ORM with bound parameters. | By construction. |
| Password hash exposure | `User.to_dict` omits `password_hash`. | `test_auth.py` |
| Uniform 401 responses | Unauthenticated API requests return JSON 401. | `test_auth.py` |

## Not implemented

These are required before any deployment. They are listed in the formal
plan, section 2 and section 12.

- Fixing S1 and S2. Required before anything else can be used.
- A CSRF token source for API clients, for example a `GET /api/auth/csrf`
  endpoint, with clients sending the token in an `X-CSRFToken` header. The
  design should be chosen before implementation.
- A user creation path: a CLI command such as `flask --app app create-user`,
  and possibly a registration endpoint restricted to administrators.
- Rate limiting on login.
- HTTPS enforcement and HSTS at the reverse proxy.
- Secure cookie settings: `SESSION_COOKIE_SECURE`, `SESSION_COOKIE_HTTPONLY`,
  and `SESSION_COOKIE_SAMESITE`.
- Removing the development secret fallback (S3). The application should refuse
  to start without `REAGENTVAULT_SECRET_KEY` outside development.
- Lab-level access control. Every authenticated user currently sees every
  record. The legacy model had reader, writer, creator, and admin levels per
  project and lab; none is ported yet.
- Audit trail for writes.
- Password policy beyond minimum length.

## Error handling and information disclosure

- Failed login returns the same message for an unknown email and a wrong
  password.
- Unhandled exceptions currently return an HTML page from Flask's default
  handler. This can include a traceback in debug mode. Debug mode must stay
  off in deployment. See defect A3 in `docs/api.md`.
- The CSRF failure page is HTML, not JSON, which is inconsistent with the rest
  of the API.

## Legacy OpenFreezer findings

The legacy code had these security problems, documented in the formal plan.
ReagentVault does not reproduce them, for the reasons given:

| Legacy problem | ReagentVault status |
|---|---|
| SQL injection through Python 2 backtick interpolation | Not reproduced: the data layer uses the ORM with bound parameters and no raw SQL. |
| Cross-site scripting through unescaped HTML output | Not reproduced: the service returns JSON only; there are no HTML templates. This must be rechecked when a frontend is added. |
| Open redirect and header injection in `utils.redirect` | Not reproduced: there is no redirect endpoint. |
| MD5 password hashing in SQL | Replaced by salted Werkzeug hashing. Existing legacy hashes cannot be migrated without the plaintext. |
| Cookie sessions with predictable identifiers | Replaced by signed Flask sessions. |
| No CSRF protection | CSRF protection is present but currently blocks all writes (S1). |

## Secrets

- Secrets never enter git. Database credentials, the session secret, and mail
  credentials come from environment variables. See `docs/configuration.md`.
- `.gitignore` excludes `.env`, instance databases, and caches.
- A search of the full git history found no database password, private key,
  or API key. The one credential-like literal is the development fallback
  session secret in `app/config.py` (defect S3). It is a placeholder, not a
  real secret, but it must be removed when S3 is fixed.
