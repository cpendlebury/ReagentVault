# ReagentVault web frontend

This document describes the server-rendered web interface: what each page is
for, how a user moves through it, what access it requires, how it is built, and
what it does not yet do. It describes the code as it is now.

The JSON API is documented in `docs/api.md`. The web interface and the API share
the same services, the same sessions, and the same project scoping, so a change
in one surface is visible in the other.

## Overview

| Item | Choice |
|---|---|
| Rendering | Jinja2 templates on the server. Every page is a full HTML document, except for a few fragments returned to HTMX requests. |
| Styling | Pico.css 2.1.1, plus `app/static/css/app.css`. |
| Interactivity | HTMX 2.0.4 for two in-place updates; Alpine.js 3.14.8 for delete confirmations and the project switcher. |
| Build step | None. Assets are vendored under `app/static/vendor/` and load without internet access. |
| Entry point | `/`, which redirects to `/reagents`. |
| Blueprint | `app/web/`, registered at the root path. |
| Templates | `app/templates/`, one folder per resource, plus `base.html`, `login.html`, `macros.html`, and `errors/`. |

The interface is written for a lab team working through records: dense tables,
short forms, and explicit confirmation before anything is deleted.

## Getting started

1. Create a user from the command line (see `docs/configuration.md`). Grant
   `--admin` if this person will create labs and manage users.
2. Run the server and open `http://127.0.0.1:5001/` in a browser.
3. Log in. You are taken to the reagent list, or to the Projects page if you
   have no project access yet.

A user with no membership in any lab sees only the Projects page. Access is
granted by a global ADMIN or by a lab ADMIN, through the lab's Members section.

## Navigation

The header is present on every page after login. Its items depend on the
user's access.

| Item | Shown to | Goes to |
|---|---|---|
| ReagentVault (brand) | Everyone | Reagent list. |
| Project switcher | Users with at least one readable project | A drop-down of readable projects, labelled by project name. Choosing one switches the active project immediately. |
| Reagents | Signed-in users | Reagent list. |
| Types | Signed-in users | Reagent types. |
| Containers | Signed-in users | Container list. |
| Preps | Signed-in users | Prep list. |
| Oligos | Signed-in users | Oligo profile list. |
| Projects | Signed-in users | Projects grouped by lab, with the active one marked. Also reached from the Labs pages. |
| Users | Global ADMIN only | User administration. |
| Log out | Signed-in users | Logs out (a form POST). |

Stored sequences have no top-level entry. They are reached from the detail page
of their reagent.

## Signing in and out

### Login

`GET /login` shows the form. `POST /login` checks the email and password through
the same service as the API.

- A wrong email or password shows the same message, `Invalid email or password.`
  The page does not reveal which field was wrong.
- After too many failed attempts the page returns HTTP 429 and says how many
  seconds to wait. Limits are described in `docs/configuration.md`.
- A successful login clears any previous session, then redirects.
- If the visitor came from a deep link, the original address is carried in a
  `next` parameter. It is used only when it is a same-site path that starts with
  a single `/`. Anything else, including `//host` and `/\host`, is ignored and the
  reagent list is shown instead.
- A signed-in visitor who opens `/login` is sent to the reagent list.

### Logout

Logout is a POST form in the header. It clears the session and redirects to the
login page. The form carries a CSRF token, so a link on another site cannot log
a user out.

### Session

The session is a signed cookie. It is `HttpOnly` and `SameSite=Lax`, and it is
`Secure` when `REAGENTVAULT_ENV=production`. The cookie holds the signed-in user
and the active project.

## Active project and access

Every record page works inside one active project. The active project is stored
in the session.

### How the active project is chosen

- The first readable project is used when the session has none.
- The project switcher in the header changes it. The switch is a GET request to
  `/projects/select?project_id=N`, which sets the session and shows a flash
  message such as `Switched to project 'Screening'.`
- `/projects` lists every readable project with the lab it belongs to, and
  links to each project's page.

A project the user cannot read cannot be selected. The switch returns 404.

### Access levels

Access is granted per lab. One membership covers every project of that lab.

| Level | Can |
|---|---|
| READ | View records and lists in the lab's projects. |
| WRITE | Everything READ can do, plus create, edit, and delete records. |
| ADMIN | Everything WRITE can do, plus manage the lab's members, projects, and details. |
| Global ADMIN | Everything, in every lab, without a membership. Manages labs and users. |

Two behaviours are worth knowing:

- **Out-of-scope records return 404, not 403.** A record in another project
  looks the same as one that does not exist, so a page never reveals that a
  record is there.
- **A write by a READ user returns 403.** The page renders the 403 template.
  The buttons for editing and deleting are still shown to READ users. The
  templates do not hide them yet (see Known gaps).

The one POST that READ users may make is the assembly preview
(`/sequences/<id>/assembly`), which computes a result and stores nothing.

### Users with no project

A signed-in user with no readable project is redirected to `/projects` on every
record page. The Projects, Labs, Users, login, and logout pages stay reachable.

## Common patterns

These behaviours apply across the interface.

### Lists

- Reagents, containers, preps, oligo profiles, and users page at 25 rows. A
  pager below the table shows the total, the current page, and Previous and Next
  links.
- Filters are kept across pages. A page number past the end shows the last page.
- The reagent list has a name search and a type filter. The other lists show
  the rows of the active project without filters.
- Reagent types, labs, and projects are not paged. Labs and projects are listed
  in full.

### Detail pages

A detail page shows the record in a two-column table, then its related records
in sections, each with its own add or edit links. Long text, such as sequences,
wraps rather than scrolling the page sideways.

### Forms

- Each form is a plain POST. Successful writes redirect to the record, with a
  flash message, so a browser refresh does not resubmit.
- A form that fails validation is shown again with the entered values kept and
  the error above the fields.
- Required fields are marked with the HTML `required` attribute. Other rules are
  checked on the server.
- A properties field takes a JSON object. Invalid JSON, or JSON that is not an
  object, is reported on the form.
- Numbers use number inputs with minimums where the rule is known.

### Deleting

Every delete is a POST form with a confirmation. The browser shows a dialog such
as `Delete this reagent and its records?`, and the form is sent only when the
user confirms. The confirmation is provided by Alpine.js, so without JavaScript
the delete is sent immediately (see Known gaps).

Deleting a parent removes its owned records. The detail page of each parent
says what goes with it.

### In-place updates

Two actions update part of a page without a full reload, using HTMX:

- adding and deleting wells on a container page (`containers/_wells.html`);
- deleting features on a sequence page (`sequences/_features.html`).

The browser sends the `HX-Request: true` header. The route then returns only the
updated section. Without that header, the same route redirects back to the page
as a normal form does, so both paths work.

### Flash messages

Results such as `Created reagent 'pBR322'.` or `Reagent deleted.` appear above
the page content once. They are shown on the next page the user loads.

### Error pages

| Status | Page | When |
|---|---|---|
| 400 | Bad request, with the reason | A form was submitted without a valid CSRF token, usually after the page sat open too long. The message says to reload and try again. |
| 403 | Forbidden | The user is signed in but lacks the access level for the action, or is not a global ADMIN for a user page. |
| 404 | Page not found | The record does not exist, is outside the active project, or the address is unknown. |

Unhandled errors are not caught by the interface. They return Flask's default
500 response.

## Page reference

The table lists each page, its address, and the access it needs. "Scoped"
means the record must belong to the active project. Lab and project pages use
their own rules, described in their rows.

### Reagents

| Page | Address | Access | Notes |
|---|---|---|---|
| Reagent list | `/reagents` | READ | Paged. Search by name (`q`) and filter by type (`reagent_type_id`). |
| New reagent | `/reagents/new` | WRITE | Name, type, status, description, source, restrictions, and properties. |
| Reagent detail | `/reagents/<id>` | READ | Sections: properties, sequences, chemicals, preps, and the oligo profile. Actions: Edit, Delete. |
| Edit reagent | `/reagents/<id>/edit` | WRITE | Same fields as creation. |
| Delete reagent | POST `/reagents/<id>/delete` | WRITE | Removes the reagent, its chemicals, sequences, features, and oligo profile. Preps are kept, with their reagent cleared. |

On the reagent detail page:

- **Sequences** lists each stored sequence with its type, role, length, frame,
  and coordinates. "New sequence" adds one.
- **Chemicals** lists the safety records with CAS number, hazard class, and an
  MSDS link. The link is shown only for an `http` or `https` address; any other
  stored text appears as plain text. An add form at the foot of the section
  creates a record. Each record has its own edit page and a delete action.
- **Preps** lists the preps made from the reagent, with the container and well
  when one is set.
- **Oligo profile** shows the code, protocol, and oligo type. Its actions are
  Edit profile, Primer map, Oligo map PDF, and Delete. Without a profile, a
  link creates one.

### Chemical records

| Page | Address | Access |
|---|---|---|
| Add chemical | POST `/reagents/<id>/chemicals` | WRITE |
| Edit chemical | `/chemicals/<id>/edit` | WRITE |
| Save chemical | POST `/chemicals/<id>` | WRITE |
| Delete chemical | POST `/chemicals/<id>/delete` | WRITE |

Chemical names are required. MSDS addresses must be absolute `http` or `https`
URLs; the form refuses others.

### Reagent types

| Page | Address | Access | Notes |
|---|---|---|---|
| Type list | `/reagent-types` | Any signed-in user with a project | Not paged. |
| New, edit, save, delete | `/reagent-types/...` | See Known gaps | A type with reagents cannot be deleted. |

Reagent types are global. They are not scoped to a project, and today any
signed-in user can change them. See Known gaps.

### Sequences and features

| Page | Address | Access | Notes |
|---|---|---|---|
| New sequence | `/reagents/<id>/sequences/new` | WRITE | Type (DNA, RNA, or PROTEIN), role, sequence, and optional frame, start, and end. |
| Create sequence | POST `/reagents/<id>/sequences` | WRITE | Validates the alphabet for the type. |
| Sequence detail | `/sequences/<id>` | READ | Sequence text, computed properties, and the features. |
| Edit sequence | `/sequences/<id>/edit` | WRITE | |
| Save sequence | POST `/sequences/<id>` | WRITE | |
| Delete sequence | POST `/sequences/<id>/delete` | WRITE | Confirmed. Removes its features. |
| Add feature | POST `/sequences/<id>/features` | WRITE | Form on the sequence detail page. |
| Edit feature | `/features/<id>/edit` | WRITE | |
| Save feature | POST `/features/<id>` | WRITE | |
| Delete feature | POST `/features/<id>/delete` | WRITE | Confirmed. HTMX-updated. |

On the sequence detail page:

- **Sequence** shows the text in a wrapped monospace block.
- **Properties** shows the computed values: GC, molecular weight, melting
  temperature, reverse complement, and uridine content for RNA, or the peptide
  mass for protein. A calculation the sequence cannot support is shown as an
  error rather than a number.
- **Features** lists each feature with type, name, positions, direction, size,
  and descriptor, and has per-row Edit and Delete actions.
- **Actions** link to GenBank and FASTA downloads, the restriction analysis, the
  assembly preview, the reading frames, and the vector map.

The feature form offers the legacy feature types for the sequence type. Cloning
sites and linkers are features with their own types. RNA features are refused
when saved, because the legacy taxonomy defines no RNA feature types.

### Exports and analysis

| Page | Address | Access | Output |
|---|---|---|---|
| GenBank | `/sequences/<id>/export/genbank` | READ | A text file. |
| FASTA | `/sequences/<id>/export/fasta` | READ | A text file. |
| Restriction analysis | `/sequences/<id>/restriction` | READ | A form and results (below). |
| Assembly preview | `/sequences/<id>/assembly` | READ to view; POST previews | A form and the assembled result. Nothing is saved. |
| Reading frames | `/sequences/<id>/frames` | READ | The open reading frames and a text report. |
| Vector map | `/sequences/<id>/vector-map` | READ | A PDF drawn from the stored features. |

**Restriction analysis** is a GET form, so the result can be bookmarked. Its
fields are:

- `enzymes`: a comma-separated list of enzyme names; blank means the full set.
- `topology`: `linear` or `circular`.
- `max_cuts`: an optional positive number.
- `analysis`: a checkbox that adds the full Biopython analysis text.

The page shows the sites and bands, the band report, and, when requested, the
full analysis.

**Assembly preview** is a form with the insert reagent, the strategy
(recombination, non-recombinant, or hybrid), the 5' and 3' sites, the 5' and 3'
linkers, and a reverse-insert checkbox. Blank site and linker fields use the
features stored on the vector. The result is shown on the page only. Saving it
as a sequence is a separate step that the interface does not offer yet.

### Oligos

| Page | Address | Access | Notes |
|---|---|---|---|
| Oligo list | `/oligos` | READ | Paged. Shows the code, reagent, protocol, and type, with links to the primer map and the oligo map PDF. |
| New profile | `/reagents/<id>/oligo/new` | WRITE | Optional DNA sequence, code, protocol, and oligo type. |
| Create profile | POST `/reagents/<id>/oligo` | WRITE | |
| Edit profile | `/oligos/<id>/edit` | WRITE | |
| Save profile | POST `/oligos/<id>` | WRITE | |
| Delete profile | POST `/oligos/<id>/delete` | WRITE | Confirmed. Keeps the reagent and its sequence. |
| Primer map | `/reagents/<id>/sequencing-primers` | READ | The sequencing primer map as text, with the overlapping features. |
| Oligo map | `/reagents/<id>/oligo-map` | READ | A PDF of the oligo map. |

A profile's protocol set to `sequencing` includes it in the primer map.

### Containers and wells

| Page | Address | Access | Notes |
|---|---|---|---|
| Container list | `/containers` | READ | Paged. |
| New container | `/containers/new` | WRITE | Type (required), name, size, rows, columns, number of wells, status, description, and properties. |
| Container detail | `/containers/<id>` | READ | Properties, then the wells table with an inline add form. |
| Edit container | `/containers/<id>/edit` | WRITE | Changing rows or columns updates the well count. |
| Save container | POST `/containers/<id>` | WRITE | |
| Delete container | POST `/containers/<id>/delete` | WRITE | Confirmed. Refused while the container holds wells. |
| Add well | POST `/containers/<id>/wells` | WRITE | Row and column, both at least 1. Updates in place. |
| Delete well | POST `/containers/<id>/wells/<well>/delete` | WRITE | Confirmed. Updates in place. |

Wells are shown with their letter-number label, for example `B3`, and their
row and column numbers. Row 1 is `A`, row 27 is `AA`.

### Preps

| Page | Address | Access | Notes |
|---|---|---|---|
| Prep list | `/preps` | READ | Paged. Shows the prep's reagent and well. |
| New prep | `/preps/new` | WRITE | Name, reagent, well, status, and properties. Reagent and well are chosen from drop-down lists. |
| Edit prep | `/preps/<id>/edit` | WRITE | |
| Save prep | POST `/preps/<id>` | WRITE | |
| Delete prep | POST `/preps/<id>/delete` | WRITE | Confirmed. |

### Labs, projects, and membership

| Page | Address | Access |
|---|---|---|
| Projects | `/projects` | Any signed-in user; lists readable projects by lab. |
| Switch project | GET `/projects/select?project_id=N` | Readable projects only. |
| Lab list | `/labs` | Any signed-in user; lists the labs the user can read. |
| New lab | `/labs/new`, POST `/labs` | Global ADMIN. |
| Lab detail | `/labs/<id>` | Any member of the lab, and global ADMIN. Shows the lab's projects and members. |
| Edit lab | `/labs/<id>/edit`, POST `/labs/<id>` | Lab ADMIN or global ADMIN. |
| Delete lab | POST `/labs/<id>/delete` | Global ADMIN. |
| Add member | POST `/labs/<id>/members` | Lab ADMIN or global ADMIN. Adds an existing user by email at a chosen level. |
| Change member level | POST `/labs/<id>/members/<member>` | Lab ADMIN or global ADMIN. |
| Remove member | POST `/labs/<id>/members/<member>/delete` | Lab ADMIN or global ADMIN. |
| New project | `/projects/new`, POST `/projects` | Lab ADMIN of the chosen lab, or global ADMIN. |
| Project detail | `/projects/<id>` | READ in the project's lab. |
| Edit project | `/projects/<id>/edit`, POST `/projects/<id>` | Lab ADMIN or global ADMIN. |
| Delete project | POST `/projects/<id>/delete` | Global ADMIN. |

Adding a member needs an account that already exists. The interface does not
create accounts for other people; see `docs/configuration.md` for the command
that does.

### Users (global ADMIN only)

| Page | Address | Notes |
|---|---|---|
| User list | `/users` | Paged. Shows the email, role, creation date, and actions. |
| New user | `/users/new`, POST `/users` | Email, password entered twice, and an admin checkbox. Password minimum is 8 characters. |
| Edit user | `/users/<id>/edit`, POST `/users/<id>` | Change the email, reset the password, or change the role. |
| Delete user | POST `/users/<id>/delete` | Confirmed. A signed-in administrator cannot delete their own account. |

Any other signed-in user who opens these addresses receives 403. Anyone not
signed in is sent to the login page.

## How the interface is built

### Request flow

1. `create_app` in `app/__init__.py` registers the `web` blueprint.
2. Before each request, the `web` guards run in this order:
   - `require_login` redirects anonymous visitors to `/login`, keeping the
     requested address as `next`;
   - `require_project` sends a user with no active project to `/projects`,
     unless the view carries the `project_optional` marker;
   - `check_record_scope` (in `app/web/scope.py`) finds the record identifiers
     in the URL through `app/scoping.py`. It returns 404 for a record outside
     the active project, and 403 for a POST without WRITE access, except for
     the assembly preview.
3. The view reads the form or query, calls a service in `app/services/`, and
   renders a template or redirects.
4. Templates are rendered with autoescaping on. The context processor adds
   `current_user`, `current_role`, `current_project`, `current_access`, and
   `readable_projects` to every page.

### Blueprint and modules

| Module | Covers |
|---|---|
| `app/web/__init__.py` | The blueprint, the guards, and the `project_optional` marker. |
| `app/web/auth.py` | Login, login submission, logout, and the `next` check. |
| `app/web/reagents.py` | Reagents, chemicals, and the reagent detail page. |
| `app/web/reagent_types.py` | Reagent types. |
| `app/web/sequences.py` | Sequences, features, exports, restriction, assembly, frames, and the vector map. |
| `app/web/locations.py` | Containers, wells, and preps. |
| `app/web/oligos.py` | Oligo profiles, the primer map, and the oligo map. |
| `app/web/projects.py` | Projects, labs, and lab membership. |
| `app/web/users.py` | User administration. |
| `app/web/scope.py` | Project and access checks used by the guards and routes. |
| `app/web/forms.py` | Parsing of form text: whole numbers and JSON objects. |
| `app/web/pagination.py` | The page state and links of paged lists. |

Each module is imported in `app/web/__init__.py`. A new module must be added to
that import line or its routes are not registered.

### Templates

| Folder | Contents |
|---|---|
| `base.html` | Header, navigation, flash messages, and the content block. |
| `macros.html` | The pager. |
| `login.html` | Login form. |
| `errors/` | 400, 403, and 404 pages. |
| `reagents/`, `chemicals/`, `reagent_types/` | Reagent pages. |
| `sequences/` | Sequence and feature pages, restriction, assembly, frames. `_features.html` is the HTMX fragment. |
| `containers/`, `preps/` | Container and prep pages. `_wells.html` is the HTMX fragment. |
| `oligos/` | Oligo pages and the primer map. |
| `projects/`, `labs/` | Project and lab pages. |
| `users/` | User pages. |

Fragments are named with a leading underscore and are rendered only for HTMX
requests.

### Front-end libraries

- **Pico.css** gives the base typography, forms, tables, and buttons. It is
  styled through semantic HTML: `role="button"` on links that act as buttons,
  `secondary outline` for quieter actions, and `article` for panels.
- **HTMX** is used only for the two in-place updates listed above. It sends
  `HX-Request: true`, which the routes check.
- **Alpine.js** is used for delete confirmations (`x-data` on the form with an
  `@submit` handler) and for the project switcher (`@change` submits the form).

The application stylesheet adds the layout for filters, action rows, pagers,
the properties table, and sequence text.

## Security notes

- Every form includes a hidden `csrf_token` field. The `csrf_token()` helper
  is called in each template that posts.
- Jinja escapes all output. Record text, such as names and notes, cannot inject
  markup.
- The MSDS link is rendered only for `http` and `https`, both when it is saved
  and when it is shown.
- The login `next` parameter is limited to same-site paths.
- Record access is enforced on the server by the guards and by `require_write`.
  Hiding a button is not a control.
- Login attempts are limited per address and per account. The message on the
  page tells the user how long to wait.

## Adding a page

1. Add the route to the matching module in `app/web/`. Use `@web.get` or
   `@web.post`. Keep record identifiers in the URL, so the scope guard can
   check them.
2. For a write, call `require_write()` from `app/web/scope.py` before changing
   anything, unless the route is a read-only preview.
3. For an administrator-only page, use the `admin_required` decorator from
   `app/web/users.py` or check the role in the route.
4. Mark a route `@project_optional` only when it must work without an active
   project.
5. Read form values with `request.form.get`, and parse numbers and JSON with
   `parse_int` and `parse_properties` from `app/web/forms.py`.
6. Call the service. Catch `ValueError` and re-render the form with the message
   and the entered values, or flash the message and redirect.
7. Add a template under `app/templates/<resource>/`, extending `base.html`, with a
   CSRF field in every POST form and a delete confirmation for destructive
   actions.
8. Add a test in the matching `tests/test_web_*.py` file, and update this page.

## Known gaps

These are accurate at this revision. Each is a deliberate open item, not a
hidden one.

1. **Reagent types have no write check.** Types are global, and the web and
   API routes for them do not require WRITE or ADMIN. Any signed-in user with a
   project, including a READ-only member, can create, edit, or delete a type.
   This should be restricted to global ADMIN or lab ADMIN.
2. **Edit and delete buttons are shown to READ users.** The server returns 403,
   but the page offers the action. Hiding the controls for users without WRITE
   is a template change.
3. **The project switcher needs JavaScript.** It has no submit button, so
   without Alpine.js it cannot be used. The switch itself is a GET request, so
   it changes session state without the CSRF token. The effect is limited to
   choosing among projects the user can already read, but it should become a
   POST with a button.
4. **Delete confirmations need JavaScript.** Without Alpine.js, a delete form is
   sent without asking.
5. **The HTMX fallback is a full redirect.** It works, but a user without
   JavaScript sees a page reload rather than an in-place update.
6. **No audit trail.** Writes, membership changes, and role changes are not
   recorded.
7. **Lab and project lists are not paged.** Reagent types are not paged either.
8. **The reagent search covers only the name.** There is no search by
   description, sequence, or property.
9. **The assembly preview cannot be saved.** Its output is shown on the page
   only.
10. **The insert choice lists every reagent in the project**, not only those
    with a DNA sequence.
11. **Deleting a well that a prep uses is not refused.** The prep keeps a
    reference to a well that no longer exists. The API behaves the same way
    (see `docs/api.md`).
12. **No self-registration and no password reset by email.** The Users pages
    create accounts for an administrator, who sets the password. The first
    account comes from the command line.
13. **The session has no idle timeout.** The application sets no expiry, so a
    cookie stays valid until the browser discards it or the user logs out. A
    removed membership takes effect on the next request, because access is
    read on every request.

## Related documents

- `docs/architecture.md`: layers, models, and the scoping design.
- `docs/api.md`: the JSON surface that shares these services.
- `docs/security.md`: the controls and the open risks.
- `docs/configuration.md`: running the server and creating users.
- `docs/development.md`: tests and conventions.
