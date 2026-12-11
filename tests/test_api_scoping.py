"""Tests for JSON API project scoping."""

import pytest

from app import create_app
from app.config import TestingConfig
from app.db import db
from app.services import AccessService, LocationService, ReagentService, UserService

EMAIL = "api-scope@example.com"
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
    """Return an API client signed in as a project ADMIN."""
    with app.app_context():
        user = UserService().create_user(email=EMAIL, password=PASSWORD)
        access = AccessService()
        lab = access.create_lab("API Lab")
        project = access.create_project(lab.id, "API Project")
        access.add_member(lab.id, user.id, "ADMIN")

    test_client = app.test_client()
    response = test_client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert response.status_code == 200
    return test_client


def _login(app, email: str, password: str = PASSWORD):
    """Return a new API client signed in as the given user."""
    test_client = app.test_client()
    response = test_client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    return test_client


def _project(name: str = "Project"):
    """Create a project in the shared API test lab."""
    access = AccessService()
    lab = access.get_lab_by_name("API Lab") or access.create_lab("API Lab")
    return access.create_project(lab.id, name)


def _active_project(name: str = "API Project"):
    """Return the named project, which is the client's active one."""
    return [project for project in AccessService().list_projects() if project.name == name][0]


# ---------------------------------------------------------------------
# Project listing and selection
# ---------------------------------------------------------------------


def test_projects_list_and_select(client):
    """The API lists readable projects and switches the active one."""
    listed = client.get("/api/projects")
    assert listed.status_code == 200
    items = listed.get_json()["items"]
    assert len(items) == 1
    assert items[0]["name"] == "API Project"
    assert items[0]["lab_name"] == "API Lab"
    assert items[0]["access_level"] == "ADMIN"

    # A project in another lab: the test user has no membership there yet.
    second_lab = AccessService().create_lab("Second Lab")
    second = AccessService().create_project(second_lab.id, "Second Project")
    refused = client.post("/api/projects/select", json={"project_id": second.id})
    assert refused.status_code == 404

    user = UserService().get_user_by_email(EMAIL)
    AccessService().add_member(second.lab_id, user.id, "READ")
    selected = client.post("/api/projects/select", json={"project_id": second.id})
    assert selected.status_code == 200
    assert selected.get_json()["project_id"] == second.id

    refreshed = [item for item in client.get("/api/projects").get_json()["items"] if item["id"] == second.id][0]
    assert refreshed["access_level"] == "READ"


def test_select_rejects_a_malformed_project_id(client):
    """A missing or non-integer project id is a 400."""
    assert client.post("/api/projects/select", json={}).status_code == 400
    assert client.post("/api/projects/select", json={"project_id": "one"}).status_code == 400


# ---------------------------------------------------------------------
# Record visibility and write access
# ---------------------------------------------------------------------


def test_records_are_scoped(client):
    """Only records of the active project are listed or reachable."""
    active = _active_project()
    other = _project("Other Project")
    visible = ReagentService().create_reagent(name="visible-reagent", project_id=active.id)
    hidden = ReagentService().create_reagent(name="hidden-reagent", project_id=other.id)

    listing = client.get("/api/reagents")
    names = [item["name"] for item in listing.get_json()["items"]]
    assert "visible-reagent" in names
    assert "hidden-reagent" not in names

    assert client.get(f"/api/reagents/{visible.id}").status_code == 200
    assert client.get(f"/api/reagents/{hidden.id}").status_code == 404
    # A nested list of an unknown parent is a 404, not an empty list.
    assert client.get(f"/api/reagents/{hidden.id}/chemicals").status_code == 404


def test_write_requires_write_access(app):
    """READ membership allows reads and refuses every write."""
    project = _project("Read Only")
    reader = UserService().create_user(email="api-reader@example.com", password=PASSWORD)
    AccessService().add_member(project.lab_id, reader.id, "READ")
    reader_client = _login(app, "api-reader@example.com")
    reagent = ReagentService().create_reagent(name="read-only-reagent", project_id=project.id)

    assert reader_client.get(f"/api/reagents/{reagent.id}").status_code == 200
    assert reader_client.post("/api/reagents", json={"name": "nope"}).status_code == 403
    assert reader_client.put(f"/api/reagents/{reagent.id}", json={"name": "changed"}).status_code == 403
    assert reader_client.delete(f"/api/reagents/{reagent.id}").status_code == 403


def test_no_project_returns_403(app):
    """A signed-in user without membership cannot read project data."""
    UserService().create_user(email="api-nobody@example.com", password=PASSWORD)
    nobody = _login(app, "api-nobody@example.com")

    assert nobody.get("/api/reagents").status_code == 403
    assert nobody.get("/api/reagent-types").status_code == 200
    projects = nobody.get("/api/projects")
    assert projects.status_code == 200
    assert projects.get_json()["items"] == []


def test_create_uses_the_active_project(client):
    """A record created through the API is assigned to the active project."""
    response = client.post("/api/reagents", json={"name": "new-reagent"})
    assert response.status_code == 201
    assert response.get_json()["item"]["project_id"] == _active_project().id


def test_global_admin_can_select_any_project(app):
    """A global ADMIN bypasses membership and can select any project."""
    admin = UserService().create_user(email="api-admin@example.com", password=PASSWORD)
    UserService().set_user_role(admin.id, "ADMIN")
    _project("Admin First")
    second = _project("Admin Second")
    hidden = ReagentService().create_reagent(name="admin-hidden", project_id=second.id)

    admin_client = _login(app, "api-admin@example.com")
    selected = admin_client.post("/api/projects/select", json={"project_id": second.id})
    assert selected.status_code == 200
    assert admin_client.get(f"/api/reagents/{hidden.id}").status_code == 200


def test_reagent_type_writes_need_global_admin(client, app):
    """A project ADMIN can read types but not change this global taxonomy (R1)."""
    assert client.get("/api/reagent-types").status_code == 200

    refused = client.post("/api/reagent-types", json={"name": "Promoter"})
    assert refused.status_code == 403

    admin = UserService().create_user(email="type-admin@example.com", password=PASSWORD)
    UserService().set_user_role(admin.id, "ADMIN")
    admin_client = _login(app, "type-admin@example.com")

    allowed = admin_client.post("/api/reagent-types", json={"name": "Promoter"})
    assert allowed.status_code == 201


def test_prep_references_are_scoped(client):
    """A prep cannot point at a reagent or well of another project."""
    active = _active_project()
    other = _project("Other Project")
    container = LocationService().create_container("Plate", project_id=active.id)
    well = LocationService().create_well(container.id, 1, 1)
    foreign_reagent = ReagentService().create_reagent(name="foreign-reagent", project_id=other.id)

    create = client.post(
        "/api/preps",
        json={"name": "bad-prep", "reagent_id": foreign_reagent.id, "well_id": well.id},
    )
    assert create.status_code == 400

    prep = LocationService().create_prep("good-prep", well_id=well.id, project_id=active.id)
    update = client.put(f"/api/preps/{prep.id}", json={"reagent_id": foreign_reagent.id})
    assert update.status_code == 400
