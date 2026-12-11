"""Tests for the ReagentVault reagent domain JSON API and service."""

import pytest

from app import create_app
from app.config import TestingConfig
from app.db import db
from app.services import ReagentService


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
        UserService().create_user(email="reagent-tests@example.com", password="test-password-123")
        access = AccessService()
        lab = access.create_lab("Test Lab")
        project = access.create_project(lab.id, "Test Project")
        user = UserService().get_user_by_email("reagent-tests@example.com")
        access.add_member(lab.id, user.id, "ADMIN")
        # Reagent type writes are global-ADMIN only.
        UserService().set_user_role(user.id, "ADMIN")

    test_client = app.test_client()
    login = test_client.post(
        "/api/auth/login",
        json={"email": "reagent-tests@example.com", "password": "test-password-123"},
    )
    assert login.status_code == 200
    return test_client


@pytest.fixture()
def service(app):
    """Return the reagent service bound to the test application context."""
    return ReagentService()


def _create_reagent_type(client, name: str = "Vector") -> dict:
    """Create a reagent type via the API and return the JSON response body."""
    response = client.post("/api/reagent-types", json={"name": name})
    assert response.status_code == 201
    return response.get_json()["item"]


def _create_reagent(client, name: str, reagent_type_id: int) -> dict:
    """Create a reagent via the API and return the JSON response body."""
    response = client.post(
        "/api/reagents",
        json={"name": name, "reagent_type_id": reagent_type_id},
    )
    assert response.status_code == 201
    return response.get_json()["item"]


# ---------------------------------------------------------------------
# Reagent type endpoints
# ---------------------------------------------------------------------


def test_create_and_get_reagent_type(client):
    """A reagent type can be created, listed, fetched, and deleted."""
    created = client.post("/api/reagent-types", json={"name": "Vector"})
    assert created.status_code == 201
    body = created.get_json()["item"]
    assert body["name"] == "Vector"
    assert body["status"] == "ACTIVE"

    listed = client.get("/api/reagent-types")
    assert listed.status_code == 200
    assert len(listed.get_json()["items"]) == 1

    fetched = client.get(f"/api/reagent-types/{body['id']}")
    assert fetched.status_code == 200
    assert fetched.get_json()["item"]["id"] == body["id"]

    missing = client.get("/api/reagent-types/999")
    assert missing.status_code == 404


def test_create_reagent_type_rejects_invalid_payloads(client):
    """Reagent type creation rejects blank or duplicate names."""
    blank = client.post("/api/reagent-types", json={"name": "   "})
    assert blank.status_code == 400

    created = client.post("/api/reagent-types", json={"name": "Oligo"})
    assert created.status_code == 201

    duplicate = client.post("/api/reagent-types", json={"name": "Oligo"})
    assert duplicate.status_code == 400


def test_update_and_delete_reagent_type(client):
    """A reagent type can be updated and deleted when unassigned."""
    created = client.post("/api/reagent-types", json={"name": "Vector"})
    reagent_type_id = created.get_json()["item"]["id"]

    updated = client.put(f"/api/reagent-types/{reagent_type_id}", json={"status": "DEPRECATED"})
    assert updated.status_code == 200
    assert updated.get_json()["item"]["status"] == "DEPRECATED"

    deleted = client.delete(f"/api/reagent-types/{reagent_type_id}")
    assert deleted.status_code == 204

    missing = client.delete(f"/api/reagent-types/{reagent_type_id}")
    assert missing.status_code == 404


def test_delete_reagent_type_rejected_when_in_use(service, client):
    """A reagent type that is still assigned to a reagent cannot be deleted."""
    reagent_type = service.create_reagent_type(name="Vector")
    reagent = service.create_reagent(name="pLac2", reagent_type_id=reagent_type.id)

    assert reagent_type.id is not None
    assert reagent.id is not None

    response = client.delete(f"/api/reagent-types/{reagent_type.id}")
    assert response.status_code == 400


# ---------------------------------------------------------------------
# Reagent endpoints
# ---------------------------------------------------------------------


def test_create_and_list_reagents(client):
    """Reagents can be created, listed with filters, and fetched."""
    reagent_type = _create_reagent_type(client, name="Vector")
    reagent = _create_reagent(client, name="pLac2", reagent_type_id=reagent_type["id"])

    listed = client.get("/api/reagents")
    assert listed.status_code == 200
    assert len(listed.get_json()["items"]) == 1

    by_type = client.get(f"/api/reagents?reagent_type_id={reagent_type['id']}")
    assert by_type.status_code == 200
    assert len(by_type.get_json()["items"]) == 1

    by_query = client.get("/api/reagents?q=pLac2")
    assert by_query.status_code == 200
    assert len(by_query.get_json()["items"]) == 1


def test_get_reagent_not_found(client):
    """Fetching an unknown reagent returns 404."""
    response = client.get("/api/reagents/999")
    assert response.status_code == 404


def test_create_reagent_rejects_invalid_payloads(client):
    """Reagent creation rejects blank names and unknown types."""
    blank = client.post("/api/reagents", json={"name": ""})
    assert blank.status_code == 400

    created = _create_reagent_type(client, name="Vector")
    unknown_type = client.post(
        "/api/reagents",
        json={"name": "pLac2", "reagent_type_id": 999},
    )
    assert unknown_type.status_code == 400


def test_update_reagent(client):
    """A reagent can be partially updated."""
    reagent_type = _create_reagent_type(client, name="Vector")
    reagent = _create_reagent(client, name="pLac2", reagent_type_id=reagent_type["id"])

    updated = client.put(f"/api/reagents/{reagent['id']}", json={"description": "LacZ reporter"})
    assert updated.status_code == 200
    assert updated.get_json()["item"]["description"] == "LacZ reporter"


def test_delete_reagent_removes_chemicals(client):
    """Deleting a reagent also removes its chemical records."""
    reagent_type = _create_reagent_type(client, name="Vector")
    reagent = _create_reagent(client, name="pLac2", reagent_type_id=reagent_type["id"])

    created_chemical = client.post(
        f"/api/reagents/{reagent['id']}/chemicals",
        json={"name": "DMSO", "cas_number": "67-56-1", "hazard_class": "Flammable"},
    )
    assert created_chemical.status_code == 201

    chemical_id = created_chemical.get_json()["item"]["id"]

    deleted_reagent = client.delete(f"/api/reagents/{reagent['id']}")
    assert deleted_reagent.status_code == 204

    # The reagent is gone, so its nested list is a 404, and the chemical row
    # itself was removed with it.
    chemicals = client.get(f"/api/reagents/{reagent['id']}/chemicals")
    assert chemicals.status_code == 404
    assert ReagentService().get_chemical(chemical_id) is None


# ---------------------------------------------------------------------
# Chemical endpoints
# ---------------------------------------------------------------------


def test_create_and_delete_chemical(client):
    """A chemical can be created under a reagent and then deleted."""
    reagent_type = _create_reagent_type(client, name="Vector")
    reagent = _create_reagent(client, name="pLac2", reagent_type_id=reagent_type["id"])

    created = client.post(
        f"/api/reagents/{reagent['id']}/chemicals",
        json={"name": "DMSO", "cas_number": "67-56-1", "hazard_class": "Flammable"},
    )
    assert created.status_code == 201
    chemical_id = created.get_json()["item"]["id"]

    listed = client.get(f"/api/reagents/{reagent['id']}/chemicals")
    assert listed.status_code == 200
    assert len(listed.get_json()["items"]) == 1

    standalone = client.get("/api/chemicals")
    assert standalone.status_code == 200
    assert len(standalone.get_json()["items"]) == 1

    fetched = client.get(f"/api/chemicals/{chemical_id}")
    assert fetched.status_code == 200
    assert fetched.get_json()["item"]["cas_number"] == "67-56-1"

    deleted = client.delete(f"/api/reagents/{reagent['id']}/chemicals/{chemical_id}")
    assert deleted.status_code == 204

    missing = client.delete(f"/api/reagents/{reagent['id']}/chemicals/{chemical_id}")
    assert missing.status_code == 404


def test_nested_chemical_delete_checks_the_reagent(client):
    """A chemical cannot be deleted through another reagent's path (A1)."""
    reagent_type = _create_reagent_type(client, name="Vector")
    owner = _create_reagent(client, name="owner", reagent_type_id=reagent_type["id"])
    other = _create_reagent(client, name="other", reagent_type_id=reagent_type["id"])
    chemical = client.post(f"/api/reagents/{owner['id']}/chemicals", json={"name": "DMSO"})
    chemical_id = chemical.get_json()["item"]["id"]

    wrong = client.delete(f"/api/reagents/{other['id']}/chemicals/{chemical_id}")
    assert wrong.status_code == 404
    assert ReagentService().get_chemical(chemical_id) is not None

    right = client.delete(f"/api/reagents/{owner['id']}/chemicals/{chemical_id}")
    assert right.status_code == 204
    assert ReagentService().get_chemical(chemical_id) is None


def test_chemical_msds_url_must_be_http(client):
    """Only absolute http and https MSDS URLs are stored."""
    reagent_type = _create_reagent_type(client, name="Vector")
    reagent = _create_reagent(client, name="pLac2", reagent_type_id=reagent_type["id"])

    for bad_url in ("javascript:alert(1)", "data:text/html,x", "/relative/path"):
        response = client.post(
            f"/api/reagents/{reagent['id']}/chemicals",
            json={"name": "DMSO", "msds_url": bad_url},
        )
        assert response.status_code == 400

    good = client.post(
        f"/api/reagents/{reagent['id']}/chemicals",
        json={"name": "DMSO", "msds_url": "https://example.org/msds.pdf"},
    )
    assert good.status_code == 201
    assert good.get_json()["item"]["msds_url"] == "https://example.org/msds.pdf"


def test_create_chemical_for_unknown_reagent(client):
    """Creating a chemical for an unknown reagent returns 404."""
    response = client.post("/api/reagents/999/chemicals", json={"name": "DMSO"})
    assert response.status_code == 404
