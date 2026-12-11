"""Tests for the ReagentVault oligo profile JSON API and service."""

import pytest

from app import create_app
from app.config import TestingConfig
from app.db import db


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
        UserService().create_user(email="oligo-tests@example.com", password="test-password-123")
        access = AccessService()
        lab = access.create_lab("Test Lab")
        project = access.create_project(lab.id, "Test Project")
        access.add_member(lab.id, UserService().get_user_by_email("oligo-tests@example.com").id, "ADMIN")
        UserService().set_user_role(UserService().get_user_by_email("oligo-tests@example.com").id, "ADMIN")

    test_client = app.test_client()
    login = test_client.post(
        "/api/auth/login",
        json={"email": "oligo-tests@example.com", "password": "test-password-123"},
    )
    assert login.status_code == 200
    return test_client


def _create_reagent(client, name: str = "oligo-1") -> dict:
    """Create an Oligo reagent through the API, reusing the type when present."""
    types = client.get("/api/reagent-types").get_json()["items"]
    existing = [item for item in types if item["name"].lower() == "oligo"]
    if existing:
        reagent_type_id = existing[0]["id"]
    else:
        reagent_type = client.post("/api/reagent-types", json={"name": "Oligo"})
        assert reagent_type.status_code == 201
        reagent_type_id = reagent_type.get_json()["item"]["id"]

    reagent = client.post("/api/reagents", json={"name": name, "reagent_type_id": reagent_type_id})
    assert reagent.status_code == 201
    return reagent.get_json()["item"]


def _create_oligo(client, reagent_id: int, **payload) -> dict:
    """Create an oligo profile through the API and return the JSON item."""
    body = {"sequence": "ATGCGC", "protocol": "sequencing"}
    body.update(payload)
    response = client.post(f"/api/reagents/{reagent_id}/oligo", json=body)
    assert response.status_code == 201
    return response.get_json()["item"]


def test_create_oligo_with_sequence(client):
    """An oligo profile is created together with its DNA sequence."""
    reagent = _create_reagent(client)

    created = _create_oligo(client, reagent["id"], code="O1", oligo_type="primer")
    assert created["reagent_id"] == reagent["id"]
    assert created["code"] == "O1"
    assert created["display_code"] == "O1"
    assert created["protocol"] == "sequencing"
    assert created["oligo_type"] == "primer"

    fetched = client.get(f"/api/reagents/{reagent['id']}/oligo")
    assert fetched.status_code == 200
    assert fetched.get_json()["item"]["id"] == created["id"]

    sequences = client.get(f"/api/reagents/{reagent['id']}/sequences")
    assert len(sequences.get_json()["items"]) == 1
    assert sequences.get_json()["items"][0]["sequence"] == "ATGCGC"


def test_create_oligo_uses_an_existing_sequence(client):
    """The profile can be created for a reagent whose DNA is already stored."""
    reagent = _create_reagent(client)
    client.post(
        f"/api/reagents/{reagent['id']}/sequences",
        json={"sequence_type": "DNA", "sequence": "GGGCCC"},
    )

    created = _create_oligo(client, reagent["id"], sequence=None, code=None)
    assert created["display_code"] == f"O{reagent['id']}"


def test_create_oligo_requires_a_sequence(client):
    """A profile cannot be created for a reagent without DNA and without text."""
    reagent = _create_reagent(client)

    response = client.post(f"/api/reagents/{reagent['id']}/oligo", json={"protocol": "sequencing"})
    assert response.status_code == 400


def test_create_oligo_rejects_duplicates(client):
    """A reagent has one profile, and a display code is unique across profiles."""
    first = _create_reagent(client, name="oligo-1")
    second = _create_reagent(client, name="oligo-2")

    _create_oligo(client, first["id"], code="O1")

    same_reagent = client.post(f"/api/reagents/{first['id']}/oligo", json={"protocol": "PCR"})
    assert same_reagent.status_code == 400

    same_code = client.post(f"/api/reagents/{second['id']}/oligo", json={"sequence": "GGGCCC", "code": "O1"})
    assert same_code.status_code == 400


def test_list_oligos_filters_by_protocol(client):
    """The profile list filters on the protocol, case insensitively."""
    first = _create_reagent(client, name="oligo-1")
    second = _create_reagent(client, name="oligo-2")
    _create_oligo(client, first["id"], protocol="sequencing")
    _create_oligo(client, second["id"], protocol="PCR")

    all_items = client.get("/api/oligos")
    assert len(all_items.get_json()["items"]) == 2

    sequencing = client.get("/api/oligos?protocol=SEQUENCING")
    assert len(sequencing.get_json()["items"]) == 1
    assert sequencing.get_json()["items"][0]["reagent_id"] == first["id"]


def test_update_oligo(client):
    """An oligo profile can be updated, and a taken code is refused."""
    first = _create_reagent(client, name="oligo-1")
    second = _create_reagent(client, name="oligo-2")
    created = _create_oligo(client, first["id"], code="O1")
    _create_oligo(client, second["id"], code="O2")

    updated = client.put(f"/api/oligos/{created['id']}", json={"protocol": "PCR", "oligo_type": "probe"})
    assert updated.status_code == 200
    assert updated.get_json()["item"]["protocol"] == "PCR"
    assert updated.get_json()["item"]["oligo_type"] == "probe"

    duplicate = client.put(f"/api/oligos/{created['id']}", json={"code": "O2"})
    assert duplicate.status_code == 400


def test_delete_oligo_keeps_the_reagent(client):
    """Deleting a profile leaves the reagent and its sequence in place."""
    reagent = _create_reagent(client)
    created = _create_oligo(client, reagent["id"])

    assert client.delete(f"/api/oligos/{created['id']}").status_code == 204
    assert client.get(f"/api/oligos/{created['id']}").status_code == 404
    assert client.get(f"/api/reagents/{reagent['id']}").status_code == 200
    assert len(client.get(f"/api/reagents/{reagent['id']}/sequences").get_json()["items"]) == 1


def test_delete_reagent_cascades_oligo(client):
    """Deleting a reagent removes its oligo profile."""
    reagent = _create_reagent(client)
    created = _create_oligo(client, reagent["id"])

    assert client.delete(f"/api/reagents/{reagent['id']}").status_code == 204
    assert client.get(f"/api/oligos/{created['id']}").status_code == 404


def test_oligo_routes_not_found(client):
    """Unknown identifiers return 404 from every profile route."""
    assert client.get("/api/oligos/999").status_code == 404
    assert client.put("/api/oligos/999", json={"protocol": "PCR"}).status_code == 404
    assert client.delete("/api/oligos/999").status_code == 404
    assert client.get("/api/reagents/999/oligo").status_code == 404
    assert client.post("/api/reagents/999/oligo", json={"sequence": "ATGC"}).status_code == 404


# ---------------------------------------------------------------------
# Sequencing primer map and oligo map
# ---------------------------------------------------------------------


def _create_vector(client, sequence_text: str = "ATGCATGCATGCATGC", name: str = "vector-1") -> dict:
    """Create a reagent holding a DNA sequence, for the mapping routes."""
    reagent = _create_reagent(client, name=name)
    stored = client.post(
        f"/api/reagents/{reagent['id']}/sequences",
        json={"sequence_type": "DNA", "sequence": sequence_text},
    )
    assert stored.status_code == 201
    return reagent


def test_sequencing_primer_map(client):
    """The primer map lists sequencing oligos and excludes other protocols."""
    vector = _create_vector(client)
    sequencing = _create_reagent(client, name="primer-1")
    _create_oligo(client, sequencing["id"], sequence="ATGCATGC", protocol="sequencing", code="O1")
    other = _create_reagent(client, name="primer-2")
    _create_oligo(client, other["id"], sequence="ATGCATGC", protocol="PCR", code="O2")

    response = client.get(f"/api/reagents/{vector['id']}/sequencing-primers")
    assert response.status_code == 200
    content = response.get_json()["item"]["content"]
    assert f"Sequencing Primers for {vector['id']}" in content
    assert "O1 primer-1: atgcatgc, forward" in content
    assert "O2" not in content


def test_sequencing_primer_map_requires_dna(client):
    """A vector without a DNA sequence cannot be mapped."""
    reagent = _create_reagent(client)

    response = client.get(f"/api/reagents/{reagent['id']}/sequencing-primers")
    assert response.status_code == 400
    assert client.get("/api/reagents/999/sequencing-primers").status_code == 404


def test_oligo_map_pdf(client):
    """The oligo map is returned as a PDF document."""
    vector = _create_vector(client)
    oligo = _create_reagent(client, name="primer-1")
    _create_oligo(client, oligo["id"], sequence="ATGCATGC", protocol="sequencing")

    response = client.get(f"/api/reagents/{vector['id']}/oligo-map")
    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    assert response.data.startswith(b"%PDF")

    assert client.get("/api/reagents/999/oligo-map").status_code == 404
