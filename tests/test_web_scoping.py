"""Tests for the ReagentVault lab and project scoping in the web UI."""

import pytest

from app import create_app
from app.config import TestingConfig
from app.db import db
from app.services import AccessService, LocationService, ReagentService, UserService

ADMIN_EMAIL = "scope-admin@example.com"
PASSWORD = "test-password-123"


@pytest.fixture()
def app():
    """Create a fresh application instance backed by in-memory SQLite."""
    app = create_app(config_object=TestingConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    """Return a test client with a global administrator, not logged in."""
    with app.app_context():
        service = UserService()
        admin = service.create_user(email=ADMIN_EMAIL, password=PASSWORD)
        service.set_user_role(admin.id, "ADMIN")

    return app.test_client()


def _login(client, email: str = ADMIN_EMAIL):
    """Submit the login form and return the response."""
    return client.post("/login", data={"email": email, "password": PASSWORD})


def _create_user(email: str):
    """Create a regular user directly through the service."""
    return UserService().create_user(email=email, password=PASSWORD)


def _make_project(name: str = "Project A"):
    """Create a project in a shared test lab."""
    access = AccessService()
    lab = access.get_lab_by_name("Test Lab") or access.create_lab("Test Lab")
    return access.create_project(lab.id, name)


def _add_member(project, user, level: str):
    """Add a user to a project with an access level."""
    return AccessService().add_member(project.lab_id, user.id, level)


def _create_reagent(name: str, project_id: int):
    """Create a reagent inside a project."""
    return ReagentService().create_reagent(name=name, project_id=project_id)


# ---------------------------------------------------------------------
# Lab and project administration
# ---------------------------------------------------------------------


def test_global_admin_creates_lab_and_project(client):
    """A global administrator creates a lab and a project through the forms."""
    _login(client)

    created_lab = client.post("/labs", data={"name": "Main Lab", "status": "ACTIVE", "description": ""})
    assert created_lab.status_code == 302
    lab = AccessService().get_lab_by_name("Main Lab")
    assert lab is not None

    created_project = client.post(
        "/projects",
        data={"lab_id": str(lab.id), "name": "Main Project", "status": "ACTIVE", "description": ""},
    )
    assert created_project.status_code == 302
    assert AccessService().list_projects()[0].name == "Main Project"


def test_non_admin_cannot_create_labs(client):
    """Any user can list labs, but only an administrator can create one."""
    _create_user("plain@example.com")
    _login(client, "plain@example.com")
    assert client.get("/labs").status_code == 200
    assert client.get("/labs/new").status_code == 403


# ---------------------------------------------------------------------
# Project visibility and access levels
# ---------------------------------------------------------------------


def test_no_project_redirects_to_projects(client):
    """A signed-in user without membership is sent to the project page."""
    _create_user("nobody@example.com")
    _login(client, "nobody@example.com")

    response = client.get("/reagents")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/projects")
    # The project, lab, and user pages are explicitly marked as reachable
    # without an active project; the record pages are not.
    assert client.get("/projects").status_code == 200
    assert client.get("/labs").status_code == 200


def test_other_project_records_are_hidden(client):
    """Records of a project the user does not belong to are invisible."""
    project_a = _make_project("Project A")
    project_b = _make_project("Project B")
    member = _create_user("member@example.com")
    _add_member(project_a, member, "READ")
    hidden = _create_reagent("hidden-reagent", project_b.id)
    _create_reagent("visible-reagent", project_a.id)
    hidden_container = LocationService().create_container("Plate", name="hidden-box", project_id=project_b.id)

    _login(client, "member@example.com")
    listing = client.get("/reagents")
    assert b"visible-reagent" in listing.data
    assert b"hidden-reagent" not in listing.data
    assert client.get(f"/reagents/{hidden.id}").status_code == 404
    assert client.get(f"/containers/{hidden_container.id}").status_code == 404


def test_read_member_can_view_but_not_write(client):
    """READ access allows pages but refuses every write."""
    project = _make_project()
    reader = _create_user("reader@example.com")
    _add_member(project, reader, "READ")
    reagent = _create_reagent("p-read", project.id)
    container = LocationService().create_container("Plate", project_id=project.id)

    _login(client, "reader@example.com")
    assert client.get(f"/reagents/{reagent.id}").status_code == 200
    assert client.post(f"/reagents/{reagent.id}", data={"name": "changed"}).status_code == 403
    assert client.post("/reagents", data={"name": "new"}).status_code == 403
    assert client.post(f"/containers/{container.id}/wells", data={"row_num": "1", "col": "1"}).status_code == 403
    assert ReagentService().get_reagent(reagent.id).name == "p-read"


def test_write_member_can_create_reagent(client):
    """WRITE access allows records to be created in the active project."""
    project = _make_project()
    writer = _create_user("writer@example.com")
    _add_member(project, writer, "WRITE")

    _login(client, "writer@example.com")
    response = client.post("/reagents", data={"name": "p-write", "status": "ACTIVE", "properties": ""})
    assert response.status_code == 302

    created = ReagentService().list_reagents(query="p-write")[0]
    assert created.project_id == project.id


def test_project_switcher_changes_the_list(client):
    """Selecting another project changes what the lists show."""
    project_a = _make_project("Project A")
    project_b = _make_project("Project B")
    member = _create_user("switcher@example.com")
    # One lab membership covers every project of the lab.
    _add_member(project_a, member, "READ")
    _create_reagent("reagent-a", project_a.id)
    _create_reagent("reagent-b", project_b.id)

    _login(client, "switcher@example.com")
    first = client.get("/reagents").data
    assert b"reagent-a" in first
    assert b"reagent-b" not in first

    # The switch is a POST, since it changes the session.
    assert client.get(f"/projects/select?project_id={project_b.id}").status_code == 405
    switched = client.post("/projects/select", data={"project_id": str(project_b.id)})
    assert switched.status_code == 302
    second = client.get("/reagents").data
    assert b"reagent-b" in second
    assert b"reagent-a" not in second


# ---------------------------------------------------------------------
# Lab membership administration
# ---------------------------------------------------------------------


def test_lab_admin_manages_members(client):
    """A lab ADMIN adds, changes, and removes members."""
    project = _make_project()
    lab = project.lab
    lab_admin = _create_user("lab-admin@example.com")
    target = _create_user("target@example.com")
    _add_member(project, lab_admin, "ADMIN")

    _login(client, "lab-admin@example.com")
    added = client.post(
        f"/labs/{lab.id}/members",
        data={"email": "target@example.com", "access_level": "WRITE"},
    )
    assert added.status_code == 302

    membership = [member for member in AccessService().list_members(lab.id) if member.user_id == target.id][0]
    assert membership.access_level == "WRITE"

    updated = client.post(
        f"/labs/{lab.id}/members/{membership.id}",
        data={"access_level": "READ"},
    )
    assert updated.status_code == 302
    assert AccessService().get_member(membership.id).access_level == "READ"

    removed = client.post(f"/labs/{lab.id}/members/{membership.id}/delete")
    assert removed.status_code == 302
    assert AccessService().get_member(membership.id) is None


def test_reagent_type_writes_need_global_admin(client):
    """A READ member can list types but not create, edit, or delete them (R1)."""
    project = _make_project()
    reader = _create_user("type-reader@example.com")
    _add_member(project, reader, "READ")

    _login(client, "type-reader@example.com")
    listing = client.get("/reagent-types")
    assert listing.status_code == 200
    assert b"New reagent type" not in listing.data

    assert client.get("/reagent-types/new").status_code == 403
    assert client.post("/reagent-types", data={"name": "Promoter"}).status_code == 403


def test_read_member_does_not_see_write_controls(client):
    """READ users see records but no create, edit, or delete controls (R3)."""
    project = _make_project()
    reader = _create_user("controls-reader@example.com")
    _add_member(project, reader, "READ")
    reagent = _create_reagent("read-controls", project.id)
    container = LocationService().create_container("Plate", name="Box", project_id=project.id)

    _login(client, "controls-reader@example.com")

    listing = client.get("/reagents")
    assert b"read-controls" in listing.data
    assert b"New reagent" not in listing.data

    detail = client.get(f"/reagents/{reagent.id}")
    assert detail.status_code == 200
    assert b"New sequence" not in detail.data
    assert b"Add a chemical record" not in detail.data
    assert b"Create oligo profile" not in detail.data
    assert b"Delete" not in detail.data

    container_page = client.get(f"/containers/{container.id}")
    assert b"Add well" not in container_page.data
    assert b"Delete" not in container_page.data


def test_non_admin_cannot_manage_lab(client):
    """READ members cannot open lab administration."""
    project = _make_project()
    reader = _create_user("reader2@example.com")
    _add_member(project, reader, "READ")

    _login(client, "reader2@example.com")
    assert client.get(f"/labs/{project.lab_id}/edit").status_code == 403
    assert client.post(
        f"/labs/{project.lab_id}/members",
        data={"email": "x@example.com", "access_level": "READ"},
    ).status_code == 403
