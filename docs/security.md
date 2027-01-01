# ReagentVault security

This document records what is implemented, what is still missing, and what is
open. Read "Open risks" first. No implementation defect is open at this
revision; the open items are design gaps and deployment work.

## Open risks

| ID | Severity | Description and current mitigation |
|---|---|---|
| R4 | Low | **Login counters are best effort under concurrency.** Counts are read and written without an atomic increment, so parallel failed attempts can exceed the limit. A single attacker with many addresses is slowed, not stopped. |
| R6 | Medium | **No audit trail.** Writes, membership changes, and role changes are not recorded, so an unwanted change cannot be traced to a user. |
| R7 | Low | **No idle session timeout.** The session cookie stays valid until the browser discards it or the user logs out. Membership removal takes effect on the next request. |
| R8 | Low | **Every reader of a project sees all of its records.** Access is per lab and project, with no record-level sharing. This is the intended model for now. |
| R9 | Low | **A well referenced by a prep can be deleted.** The prep keeps a dangling reference. This is a data-integrity gap, not a confidentiality issue. |

Resolved:

| ID | Was | Resolution |
|---|---|---|
| S1 | CSRF protection blocked every write, including login, because no endpoint issued a token. | `GET /api/auth/csrf` issues a token. Login returns a fresh token for the new session. Writes send it in `X-CSRFToken`. Covered by `tests/test_csrf_and_cli.py`, which runs with CSRF enabled. |
| S2 | No way to create a user outside the tests. | `flask --app app create-user EMAIL` prompts for the password without echo. |
| S6 | The JSON API was not project scoped. | The API record guard and list filters enforce the active project and access level; `GET /api/projects` and `POST /api/projects/select` manage the selection. |
| S5 | No login rate limiting. | Failed logins are counted per address and account, and per address, in a fixed window; blocked attempts get 429 with the wait. Limits are configurable. |
| S3 | The development fallback secret was used whenever the environment variable was unset. | The factory refuses the fallback when `REAGENTVAULT_ENV` is production; development keeps it for localhost. |
| S4 | Session cookies had no explicit flags. | `HttpOnly` and `SameSite=Lax` are set, and `Secure` is set in production. |
| R1 | Reagent types had no write check. | Reagent type create, edit, and delete require the global ADMIN role on both the web and the API; reads stay open to signed-in users. |
| R2 | The project switch was a GET request. | It is a POST form with a CSRF token and a submit button, so it works without JavaScript. |
| R3 | Edit and delete controls were shown to READ users. | The templates hide write controls unless the user has WRITE or ADMIN; the server still enforces the same rule. |
| R5 | There was no HTTPS, HSTS, or reverse proxy configuration. | In production the app redirects plain HTTP with 308, sends HSTS on HTTPS responses, and trusts one proxy hop. `deploy/` has validated Gunicorn and Caddy configurations; Caddy terminates TLS and manages the certificate. |

## Implemented

| Control | Implementation | Tests |
|---|---|---|
| Password hashing | Werkzeug `generate_password_hash` (salted), stored in `User.password_hash`. | `test_auth.py`, `test_csrf_and_cli.py` |
| Password minimum length | 8 characters, enforced in `UserService.create_user` and by the CLI. | `test_csrf_and_cli.py` |
| Password entry | The CLI prompts without echo and asks for confirmation. The password is never a command-line argument. | `test_csrf_and_cli.py` |
| Credential check | `UserService.authenticate`. Failure returns a generic message, so the response does not reveal whether the email exists. | `test_auth.py` |
| Session authentication | Flask session cookie holding `user_id`. Set on login, cleared on logout. | `test_auth.py` |
| API authentication guard | `before_request` hook requires a session for every `/api` path except `/api/health`, `/api/auth/csrf`, and `/api/auth/*`. | `test_auth.py` |
| CSRF protection | Flask-WTF `CSRFProtect` enabled in `create_app` for POST, PUT, and DELETE. The token is bound to the session and sent in `X-CSRFToken` by API clients or in a hidden form field by the HTML pages. Login returns a fresh token; logout invalidates the current one. | `test_csrf_and_cli.py` (CSRF enabled); the rest of the suite runs with CSRF disabled |
| CSRF failure response | JSON 400 `{"error": "CSRF token missing or invalid."}` on `/api` paths; the rendered 400 page for HTML forms. | `test_csrf_and_cli.py` |
| Page authentication | `web.before_request` redirects page requests without a session to `/login`; the login form itself is exempt. | `test_web_ui.py` |
| HTML output escaping | Jinja autoescaping is enabled for the `.html` templates, so record text is escaped in every page. | `test_web_ui.py` |
| SQL injection | No raw SQL. Queries use the SQLAlchemy ORM with bound parameters. | By construction. |
| Password hash exposure | `User.to_dict` omits `password_hash`. | `test_auth.py` |
| Uniform 401 responses | Unauthenticated API requests return JSON 401. | `test_auth.py` |
| Admin-gated user administration | Web user pages check for the ADMIN role through `UserRole`; other signed-in users get 403. The signed-in account cannot delete itself. | `test_web_users.py` |
| Login rate limiting | Failed logins are counted per address and account (default 5) and per address (default 20) in a 15 minute window, on both the API and the web form. The counters are stored in the shared database, so workers share one window and a restart does not clear it. Blocked attempts get 429 with the wait. A success clears the account counter. | `test_login_rate_limit.py` |
| MSDS URL scheme | Chemical URLs are stored only as absolute http or https URLs, and the template renders a link only for that scheme, so a stored value cannot become a `javascript:` link. | `test_reagents_api.py`, `test_web_ui.py` |
| Production secret guard | The application factory raises when `REAGENTVAULT_ENV` is production and the secret is still the development fallback. | `test_config_hardening.py` |
| Session cookie flags | `SESSION_COOKIE_HTTPONLY` and `SESSION_COOKIE_SAMESITE=Lax` always, `SESSION_COOKIE_SECURE` in production. | `test_config_hardening.py` |
| Project scoping (web UI and JSON API) | Records belong to a project. The active project comes from the session, and every record route on both surfaces checks that its records belong to it, returning 404 otherwise. | `test_web_scoping.py`, `test_api_scoping.py` |
| Lab access levels | READ, WRITE, ADMIN per lab membership, covering every project of the lab; a global ADMIN bypasses membership. Writes need WRITE or ADMIN. | `test_web_scoping.py`, `test_api_scoping.py` |
| Global taxonomy writes | Reagent type create, edit, and delete need the global ADMIN role; reads stay open to signed-in users. | `test_api_scoping.py`, `test_web_scoping.py` |
| Control visibility | Write controls are rendered only for WRITE or ADMIN users; hiding is a convenience, not the control. | `test_web_scoping.py` |
| HTTPS and HSTS | In production, plain HTTP is redirected with 308 and HTTPS responses carry `Strict-Transport-Security`. Caddy terminates TLS. | `test_https_hardening.py` |
| Trusted proxy headers | `ProxyFix` trusts one hop for client address, scheme, and host, so the login limits key on the client. | `test_https_hardening.py` |

## Accepted limitations for v0.1.0

These items are not implemented in v0.1.0. They are known gaps from the formal
plan (sections 2 and 12) and are accepted for an early lab release; assess them
against your deployment context before exposing the service beyond a trusted
lab network.

- **No audit trail (R6, medium).** Writes, membership changes, and role changes
  are not recorded, so an undesirable change cannot be attributed to a user.
  Restrict access to trusted administrators and keep backups before making
  administrative changes.
- **Record-level sharing (R8, low).** Access is per lab and project; every
  reader of a project sees all of its records. This is the intended model for
  v0.1.0.
- **Password policy is minimum length only.** Passwords must be at least 8
  characters; there is no complexity rule, rotation policy, or breach check.
- **No bearer-token authentication.** Non-browser clients use the session and
  CSRF token flow documented in `docs/api.md`. Bearer tokens remain a possible
  later replacement and are not yet designed.

## Error handling and information disclosure

- Failed login returns the same message for an unknown email and a wrong
  password. A throttled login returns 429 with the wait, which reveals only that
  the address or account has failed repeatedly.
- Unhandled exceptions return Flask's default 500 response. With debug mode off,
  no traceback is shown. Debug mode must stay off in deployment.
- Out-of-scope records return 404, the same as a missing record, so a record in
  another project cannot be detected by its address.
- CSRF failures return JSON on API paths and the rendered 400 page for HTML
  forms.
- The MSDS link is rendered only for http and https addresses, so stored text
  cannot become a `javascript:` link.

## Legacy OpenFreezer findings

The legacy code had these security problems, documented in the formal plan.
ReagentVault does not reproduce them, for the reasons given:

| Legacy problem | ReagentVault status |
|---|---|
| SQL injection through Python 2 backtick interpolation | Not reproduced: the data layer uses the ORM with bound parameters and no raw SQL. |
| Cross-site scripting through unescaped HTML output | Not reproduced: Jinja autoescaping covers the HTML templates and the API returns JSON. New pages must keep using templates rather than assembling HTML in Python. |
| Open redirect and header injection in `utils.redirect` | Not reproduced: there is no redirect endpoint. |
| MD5 password hashing in SQL | Replaced by salted Werkzeug hashing. Existing legacy hashes cannot be migrated without the plaintext. |
| Cookie sessions with predictable identifiers | Replaced by signed Flask sessions. |
| No CSRF protection | CSRF protection is present and works through the token flow above. |

## Secrets

- Secrets never enter git. The session secret and any database credentials come
  from environment variables. See `docs/configuration.md`. The application sends
  no mail, so it holds no mail credentials.
- `.gitignore` excludes `.env`, instance databases, and caches.
- A search of the full git history found no database password, private key,
  or API key. The one credential-like literal is the development fallback
  session secret in `app/config.py`. It is a placeholder for localhost only,
  and the factory refuses it in production.
