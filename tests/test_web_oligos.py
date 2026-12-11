"""Tests for the ReagentVault web pages for oligo profiles and maps."""

import pytest

from app import create_app
from app.config import TestingConfig
from app.db import db
from app.services import AccessService, OligoService, ReagentService, SequenceStoreService

EMAIL = "web-oligo-tests@example.com"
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
    """Return a Flask test client with a seeded user, not logged in."""
    from app.services import UserService

    with app.app_context():
        user = UserService().create_user(email=EMAIL, password=PASSWORD)
        access = AccessService()
        lab = access.create_lab("Test Lab")
        project = access.create_project(lab.id, "Test Project")
        access.add_member(project.id, user.id, "ADMIN")

    return app.test_client()


def _login(client):
    """Submit the login form and return the response."""
    return client.post("/login", data={"email": EMAIL, "password": PASSWORD})


def _seed_reagent(name: str = "oligo-1"):
    """Create a reagent, reusing the Oligo type when it exists."""
    service = ReagentService()
    reagent_type = service.get_reagent_type_by_name("Oligo") or service.create_reagent_type(name="Oligo")
    return service.create_reagent(name=name, reagent_type_id=reagent_type.id)


# ---------------------------------------------------------------------
# Profile pages
# ---------------------------------------------------------------------


def test_oligo_create_and_list(client):
    """A profile is created through the form and listed with its code."""
    reagent = _seed_reagent()
    _login(client)

    created = client.post(
        f"/reagents/{reagent.id}/oligo",
        data={"sequence": "ATGCGC", "code": "O1", "protocol": "sequencing", "oligo_type": "primer"},
    )
    assert created.status_code == 302

    profile = OligoService().get_oligo(reagent.id)
    assert profile is not None
    assert profile.protocol == "sequencing"

    listing = client.get("/oligos")
    assert listing.status_code == 200
    assert b"O1" in listing.data
    assert b"oligo-1" in listing.data

    assert len(SequenceStoreService().list_sequences(reagent.id)) == 1


def test_oligo_create_validation(client):
    """A profile needs a DNA sequence, and a reagent has only one profile."""
    reagent = _seed_reagent()
    _login(client)

    missing_sequence = client.post(
        f"/reagents/{reagent.id}/oligo",
        data={"sequence": "", "protocol": "sequencing"},
    )
    assert missing_sequence.status_code == 200
    assert b"no DNA sequence" in missing_sequence.data

    created = client.post(
        f"/reagents/{reagent.id}/oligo",
        data={"sequence": "ATGCGC", "protocol": "sequencing"},
    )
    assert created.status_code == 302

    duplicate = client.post(
        f"/reagents/{reagent.id}/oligo",
        data={"sequence": "", "protocol": "PCR"},
    )
    assert duplicate.status_code == 200
    assert b"already has an oligo profile" in duplicate.data


def test_oligo_edit_and_delete(client):
    """A profile is edited and deleted, and the reagent stays."""
    reagent = _seed_reagent()
    OligoService().create_oligo(reagent.id, "ATGCGC", code="O1", protocol="sequencing")
    profile = OligoService().get_oligo(reagent.id)
    _login(client)

    edit = client.get(f"/oligos/{profile.id}/edit")
    assert edit.status_code == 200

    updated = client.post(
        f"/oligos/{profile.id}",
        data={"code": "O9", "protocol": "PCR", "oligo_type": "probe"},
    )
    assert updated.status_code == 302
    refreshed = OligoService().get_oligo_by_id(profile.id)
    assert refreshed.code == "O9"
    assert refreshed.protocol == "PCR"

    deleted = client.post(f"/oligos/{profile.id}/delete")
    assert deleted.status_code == 302
    assert OligoService().get_oligo_by_id(profile.id) is None
    assert ReagentService().get_reagent(reagent.id) is not None


# ---------------------------------------------------------------------
# Primer map and oligo map
# ---------------------------------------------------------------------


def test_primer_map_page(client):
    """The primer map lists sequencing oligos and excludes other protocols."""
    vector = _seed_reagent(name="vector-1")
    SequenceStoreService().create_sequence(vector.id, "ATGCATGCATGCATGC", "DNA", "sequence")
    first = _seed_reagent(name="primer-1")
    OligoService().create_oligo(first.id, "ATGCATGC", code="O1", protocol="sequencing")
    second = _seed_reagent(name="primer-2")
    OligoService().create_oligo(second.id, "ATGCATGC", code="O2", protocol="PCR")
    _login(client)

    response = client.get(f"/reagents/{vector.id}/sequencing-primers")
    assert response.status_code == 200
    assert b"O1 primer-1" in response.data
    assert b"O2" not in response.data


def test_oligo_map_pdf(client):
    """The oligo map is returned as a PDF document."""
    vector = _seed_reagent(name="vector-1")
    SequenceStoreService().create_sequence(vector.id, "ATGCATGCATGCATGC", "DNA", "sequence")
    oligo = _seed_reagent(name="primer-1")
    OligoService().create_oligo(oligo.id, "ATGCATGC", protocol="sequencing")
    _login(client)

    response = client.get(f"/reagents/{vector.id}/oligo-map")
    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    assert response.data.startswith(b"%PDF")


def test_oligo_pages_guard_and_404(client):
    """Oligo pages are guarded, and unknown ids render the 404 page."""
    assert client.get("/oligos").status_code == 302
    assert client.get("/reagents/1/oligo/new").status_code == 302

    _login(client)
    assert client.get("/reagents/999/oligo/new").status_code == 404
    assert client.get("/oligos/999/edit").status_code == 404
    assert client.get("/reagents/999/sequencing-primers").status_code == 404
    assert client.get("/reagents/999/oligo-map").status_code == 404
