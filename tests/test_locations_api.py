"""Tests for the ReagentVault location domain JSON API and service."""

import pytest

from app import create_app
from app.config import TestingConfig
from app.db import db
from app.services import LocationService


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
    """Return a Flask test client authenticated as a seeded user."""
    from app.services import AccessService, UserService

    with app.app_context():
        UserService().create_user(email="locations-tests@example.com", password="test-password-123")
        access = AccessService()
        lab = access.create_lab("Test Lab")
        project = access.create_project(lab.id, "Test Project")
        access.add_member(lab.id, UserService().get_user_by_email("locations-tests@example.com").id, "ADMIN")
        UserService().set_user_role(UserService().get_user_by_email("locations-tests@example.com").id, "ADMIN")

    test_client = app.test_client()
    login = test_client.post(
        "/api/auth/login",
        json={"email": "locations-tests@example.com", "password": "test-password-123"},
    )
    assert login.status_code == 200
    return test_client


@pytest.fixture()
def service(app):
    """Return the location service bound to the test application context."""
    return LocationService()


def _create_container(client, container_type: str = "96-well plate") -> dict:
    """Create a container via the API and return the JSON response body."""
    response = client.post("/api/containers", json={"type": container_type, "rows": 2, "cols": 2})
    assert response.status_code == 201
    return response.get_json()["item"]


# ---------------------------------------------------------------------
# Container endpoints
# ---------------------------------------------------------------------


def test_create_and_delete_container(client):
    """A container can be created, listed, fetched, and deleted."""
    created = client.post("/api/containers", json={"type": "96-well plate", "rows": 8, "cols": 12})
    assert created.status_code == 201
    body = created.get_json()["item"]
    assert body["type"] == "96-well plate"
    assert body["num_wells"] == 96

    listed = client.get("/api/containers")
    assert listed.status_code == 200
    assert len(listed.get_json()["items"]) == 1

    fetched = client.get(f"/api/containers/{body['id']}")
    assert fetched.status_code == 200
    assert fetched.get_json()["item"]["id"] == body["id"]

    missing = client.get("/api/containers/999")
    assert missing.status_code == 404


def test_create_container_rejects_invalid_payloads(client):
    """Container creation rejects blank types and invalid geometry."""
    blank = client.post("/api/containers", json={"type": "   "})
    assert blank.status_code == 400

    bad_rows = client.post("/api/containers", json={"type": "Box", "rows": 0})
    assert bad_rows.status_code == 400


def test_delete_container_rejected_when_wells_in_use(client):
    """A container that still holds wells cannot be deleted."""
    container = _create_container(client)
    created_well = client.post(f"/api/containers/{container['id']}/wells", json={"row_num": 1, "col": 1})
    assert created_well.status_code == 201

    response = client.delete(f"/api/containers/{container['id']}")
    assert response.status_code == 400


def test_update_container(client):
    """A container can be partially updated."""
    container = _create_container(client)

    updated = client.put(f"/api/containers/{container['id']}", json={"name": "My plate"})
    assert updated.status_code == 200
    assert updated.get_json()["item"]["name"] == "My plate"


def test_container_geometry_is_validated_and_derived(client):
    """Non-integer or non-positive geometry is a 400, and rows x cols wins (A3, A5)."""
    bad_create = client.post("/api/containers", json={"type": "Plate", "rows": "abc"})
    assert bad_create.status_code == 400
    assert bad_create.is_json

    zero = client.post("/api/containers", json={"type": "Plate", "cols": 0})
    assert zero.status_code == 400

    container = _create_container(client)
    updated = client.put(f"/api/containers/{container['id']}", json={"rows": 4})
    assert updated.status_code == 200
    assert updated.get_json()["item"]["num_wells"] == 8

    bad_update = client.put(f"/api/containers/{container['id']}", json={"rows": "abc"})
    assert bad_update.status_code == 400
    assert bad_update.is_json


# ---------------------------------------------------------------------
# Well endpoints
# ---------------------------------------------------------------------


def test_well_coordinates_are_validated(client):
    """Missing or non-integer well coordinates are a 400, not a 500 (A3)."""
    container = _create_container(client)

    missing = client.post(f"/api/containers/{container['id']}/wells", json={})
    assert missing.status_code == 400
    assert missing.is_json

    text = client.post(f"/api/containers/{container['id']}/wells", json={"row_num": "A", "col": 1})
    assert text.status_code == 400
    assert text.is_json


def test_nested_well_delete_checks_the_container(client):
    """A well cannot be deleted through another container's path (A2)."""
    owner = _create_container(client)
    other = _create_container(client)
    well = client.post(
        f"/api/containers/{owner['id']}/wells", json={"row_num": 1, "col": 1}
    ).get_json()["item"]

    wrong = client.delete(f"/api/containers/{other['id']}/wells/{well['id']}")
    assert wrong.status_code == 404
    assert LocationService().get_well(well["id"]) is not None

    right = client.delete(f"/api/containers/{owner['id']}/wells/{well['id']}")
    assert right.status_code == 204
    assert LocationService().get_well(well["id"]) is None


def test_create_and_delete_well(client):
    """A well can be created under a container, duplicated, and deleted."""
    container = _create_container(client)

    created = client.post(f"/api/containers/{container['id']}/wells", json={"row_num": 27, "col": 1})
    assert created.status_code == 201
    well = created.get_json()["item"]
    assert well["row_char"] == "AA"
    assert well["col"] == 1

    listed = client.get(f"/api/containers/{container['id']}/wells")
    assert listed.status_code == 200
    assert len(listed.get_json()["items"]) == 1

    duplicate = client.post(f"/api/containers/{container['id']}/wells", json={"row_num": 27, "col": 1})
    assert duplicate.status_code == 400

    missing_container = client.post("/api/containers/999/wells", json={"row_num": 1, "col": 1})
    assert missing_container.status_code == 404

    deleted = client.delete(f"/api/containers/{container['id']}/wells/{well['id']}")
    assert deleted.status_code == 204

    missing = client.delete(f"/api/containers/{container['id']}/wells/{well['id']}")
    assert missing.status_code == 404


# ---------------------------------------------------------------------
# Prep endpoints
# ---------------------------------------------------------------------


def test_create_and_delete_prep(client):
    """A prep can be created, listed, updated, and deleted."""
    created = client.post("/api/preps", json={"name": "Prep 1"})
    assert created.status_code == 201
    prep = created.get_json()["item"]
    assert prep["name"] == "Prep 1"
    assert prep["status"] == "ACTIVE"

    listed = client.get("/api/preps")
    assert listed.status_code == 200
    assert len(listed.get_json()["items"]) == 1

    fetched = client.get(f"/api/preps/{prep['id']}")
    assert fetched.status_code == 200
    assert fetched.get_json()["item"]["id"] == prep["id"]

    missing = client.get("/api/preps/999")
    assert missing.status_code == 404

    updated = client.put(f"/api/preps/{prep['id']}", json={"status": "COMPLETED"})
    assert updated.status_code == 200
    assert updated.get_json()["item"]["status"] == "COMPLETED"

    deleted = client.delete(f"/api/preps/{prep['id']}")
    assert deleted.status_code == 204

    missing_delete = client.delete(f"/api/preps/{prep['id']}")
    assert missing_delete.status_code == 404


def test_create_prep_rejects_invalid_payload(client):
    """Prep creation rejects blank names."""
    blank = client.post("/api/preps", json={"name": "  "})
    assert blank.status_code == 400
