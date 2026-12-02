# ReagentVault — Session Briefing Prompt (for the next session)

You are continuing implementation of **ReagentVault**, a planned successor to the abandoned OpenFreezer reagent information management system (Nature Methods 2011, doi:10.1038/nmeth.1658; supplementary doi:10.1038/nmeth.1658).

## Mission

Build ReagentVault: a lighter, reagent-centric laboratory information management application that reuses OpenFreezer's domain logic substantially, on Python 3, Flask, and SQLite, containerized with Docker, with a web frontend and JSON API.

## Background decisions (formal plan: `/home/chris/.opencode/plan/openfreezer-revival.md`)

- **Chose option 2:** build a lighter reagent-centric successor (reuse OpenFreezer code substantially) — not an in-place revival, not a Senaite extension.
- **Stack:** Python 3 + Flask + SQLite; Docker; web + JSON API; Senaite-style ops model as deployment inspiration.
- **Decisions made:** lighter successor scope; reuse GPLv3 domain logic; security remediation mandatory before deployment; modern dependencies (Biopython 1.88, ReportLab 4.x); framework Flask; project name **ReagentVault** (decided 2026-12-03); verbose comments policy adopted; secrets handling added.
- **Open items (as of 2026-12-03):** frontend rendering strategy, MVP scope, data migration, multi-user-under-SQLite (resolved: proceed with SQLite, small team footprint), licensing path.

## Source material reviewed

- `/home/chris/bin/opencodeexperiments/OpenFreezer/nmeth.1658.pdf` + `41592_2011_BFnmeth1658_MOESM323_ESM.pdf` (main + supplementary)
- `/home/chris/bin/opencodeexperiments/OpenFreezer/Technical_Documentation.pdf`
- `/home/chris/bin/opencodeexperiments/OpenFreezer/UNIX_install_instructions.pdf`
- `/home/chris/bin/opencodeexperiments/OpenFreezer/User_Guide.pdf` (v3.2, Dec 2011)
- Live project docs: Biopython (v1.88), ReportLab (4.x), Senaite (senaite.com)

## Codebase state (OpenFreezer at `/home/chris/bin/opencodeexperiments/OpenFreezer`)

- Legacy Python 2 + PHP + Flask seed + MySQL; GPLv3 (source headers).
- Architecture: three-layer (data/presentation/domain); handler/mapper/output modules in `cgi/`; Flask seed in `OF_app/`; PHP frontend in `public/`.
- Security findings (must remediate): pervasive SQL injection via Py2 backtick interpolation (~370/454 execute calls), XSS via unescaped HTML output, open redirect/header injection via `utils.redirect`, legacy auth (MD5-in-SQL, cookie sessions), no CSRF.
- Functional bugs noted: `preview.py` uses `pvID` before assignment in a path; `well.py` returns undefined attribute; `packet.py` references undefined name.

## Environment constraints

- Working dir: `/home/chris/bin/opencodeexperiments/OpenFreezer` (source) and new repo `/home/chris/bin/opencodeexperiments/ReagentVault` (destination for successor).
- Only Python 3.13 available; no Python 2, PHP, MySQL, or runtime currently installed.
- No DB credentials committed (gitignored templates only).

## Next steps

1. Begin implementation of ReagentVault per the formal plan.
2. Follow the verbose comments policy and secrets-handling policy (recorded in the formal plan).
3. Keep default branch `master` and GPLv3 licensing.

## Explicitly out of scope for the next session unless directed

- Production deployment, data migration, frontend build-out.
- Any changes to the legacy OpenFreezer checkout at `/home/chris/bin/opencodeexperiments/OpenFreezer` unless directed.
