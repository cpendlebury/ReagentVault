"""Tests for the ReagentVault web pages for sequences and features."""

import pytest

from app import create_app
from app.config import TestingConfig
from app.db import db
from app.services import ReagentService, SequenceStoreService

EMAIL = "web-sequence-tests@example.com"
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
        UserService().create_user(email=EMAIL, password=PASSWORD)

    return app.test_client()


def _login(client):
    """Submit the login form and return the response."""
    return client.post("/login", data={"email": EMAIL, "password": PASSWORD})


def _seed_reagent(name: str = "pLac2"):
    """Create a reagent, reusing the Vector type when it exists."""
    service = ReagentService()
    reagent_type = service.get_reagent_type_by_name("Vector") or service.create_reagent_type(name="Vector")
    return service.create_reagent(name=name, reagent_type_id=reagent_type.id)


def _seed_sequence(reagent_id: int, text: str = "ATGCGC", sequence_type: str = "DNA", role: str = "sequence"):
    """Store a sequence directly through the service."""
    return SequenceStoreService().create_sequence(reagent_id, text, sequence_type, role)


# ---------------------------------------------------------------------
# Sequence pages
# ---------------------------------------------------------------------


def test_sequence_create_and_detail(client):
    """A sequence is stored through the form and its properties are shown."""
    reagent = _seed_reagent()
    _login(client)

    created = client.post(
        f"/reagents/{reagent.id}/sequences",
        data={"sequence_type": "DNA", "role": "vector", "sequence": "ATGCGC", "frame": "", "start": "", "end": ""},
    )
    assert created.status_code == 302

    sequence = SequenceStoreService().list_sequences(reagent.id)[0]
    detail = client.get(f"/sequences/{sequence.id}")
    assert detail.status_code == 200
    assert b"ATGCGC" in detail.data
    assert b"66.67" in detail.data


def test_sequence_form_validation(client):
    """Invalid sequence forms re-render with the service message."""
    reagent = _seed_reagent()
    _login(client)

    blank = client.post(f"/reagents/{reagent.id}/sequences", data={"sequence_type": "DNA", "sequence": "  "})
    assert blank.status_code == 200
    assert b"must not be blank" in blank.data

    rna_in_dna = client.post(f"/reagents/{reagent.id}/sequences", data={"sequence_type": "DNA", "sequence": "AUGC"})
    assert b"Unsupported character" in rna_in_dna.data

    bad_frame = client.post(
        f"/reagents/{reagent.id}/sequences",
        data={"sequence_type": "DNA", "sequence": "ATGC", "frame": "9"},
    )
    assert b"Frame must be an integer from 1 to 3" in bad_frame.data


def test_sequence_edit_and_delete(client):
    """A sequence is edited and deleted from the web pages."""
    reagent = _seed_reagent()
    sequence = _seed_sequence(reagent.id, role="vector")
    _login(client)

    edit = client.get(f"/sequences/{sequence.id}/edit")
    assert edit.status_code == 200

    updated = client.post(
        f"/sequences/{sequence.id}",
        data={"sequence_type": "DNA", "role": "vector", "sequence": "GGGCCC"},
    )
    assert updated.status_code == 302
    assert SequenceStoreService().get_sequence(sequence.id).sequence == "GGGCCC"

    deleted = client.post(f"/sequences/{sequence.id}/delete")
    assert deleted.status_code == 302
    assert SequenceStoreService().get_sequence(sequence.id) is None


def test_ambiguous_sequence_properties_show_error(client):
    """A calculation that refuses the sequence is shown, not raised as a 500."""
    reagent = _seed_reagent()
    sequence = _seed_sequence(reagent.id, text="ACGTN")
    _login(client)

    detail = client.get(f"/sequences/{sequence.id}")
    assert detail.status_code == 200
    assert b"could not be calculated" in detail.data


# ---------------------------------------------------------------------
# Feature editor
# ---------------------------------------------------------------------


def test_feature_add_edit_and_delete(client):
    """A feature is added, edited, and deleted from the sequence pages."""
    reagent = _seed_reagent()
    sequence = _seed_sequence(reagent.id, text="ATGCGCATGC")
    _login(client)

    added = client.post(
        f"/sequences/{sequence.id}/features",
        data={
            "type": "Promoter",
            "name": "CMV",
            "start": "1",
            "end": "6",
            "direction": "forward",
            "descriptor_type": "",
            "descriptor_name": "",
        },
    )
    assert added.status_code == 302

    feature = SequenceStoreService().list_features(sequence.id)[0]
    assert feature.feature_type == "Promoter"

    edit = client.get(f"/features/{feature.id}/edit")
    assert edit.status_code == 200

    updated = client.post(
        f"/features/{feature.id}",
        data={
            "type": "Promoter",
            "name": "EF1a",
            "start": "2",
            "end": "7",
            "direction": "reverse",
            "descriptor_type": "Expression System",
            "descriptor_name": "Mammalian",
        },
    )
    assert updated.status_code == 302
    refreshed = SequenceStoreService().get_feature(feature.id)
    assert refreshed.feature_name == "EF1a"
    assert refreshed.direction == "reverse"
    assert refreshed.descriptor_name == "Mammalian"

    deleted = client.post(f"/features/{feature.id}/delete")
    assert deleted.status_code == 302
    assert SequenceStoreService().get_feature(feature.id) is None


def test_feature_validation_shows_on_detail(client):
    """An invalid feature type re-renders the detail page with the message."""
    reagent = _seed_reagent()
    sequence = _seed_sequence(reagent.id, text="ATGCGCATGC")
    _login(client)

    response = client.post(
        f"/sequences/{sequence.id}/features",
        data={"type": "NotAType", "start": "1", "end": "2", "direction": "forward"},
    )
    assert response.status_code == 200
    assert b"not a known" in response.data
    assert SequenceStoreService().list_features(sequence.id) == []


# ---------------------------------------------------------------------
# Exports and guards
# ---------------------------------------------------------------------


def test_sequence_exports(client):
    """GenBank and FASTA downloads carry the expected headers and content."""
    reagent = _seed_reagent()
    sequence = _seed_sequence(reagent.id, text="ATGCGCATGC")
    _login(client)

    genbank = client.get(f"/sequences/{sequence.id}/export/genbank")
    assert genbank.status_code == 200
    assert genbank.headers["Content-Disposition"].startswith("attachment")
    assert genbank.data.startswith(b"LOCUS")

    fasta = client.get(f"/sequences/{sequence.id}/export/fasta")
    assert fasta.status_code == 200
    assert fasta.data.startswith(b">")


def test_sequence_pages_require_login_and_404(client):
    """Sequence pages are guarded and unknown ids render the 404 page."""
    assert client.get("/sequences/1").status_code == 302
    assert client.get("/reagents/1/sequences/new").status_code == 302

    _login(client)
    assert client.get("/sequences/999").status_code == 404
    assert client.get("/reagents/999/sequences/new").status_code == 404
