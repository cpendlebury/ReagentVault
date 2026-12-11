"""Tests for the ReagentVault web pages for sequences and features."""

import pytest

from app import create_app
from app.config import TestingConfig
from app.db import db
from app.services import AccessService, ReagentService, SequenceStoreService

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
        user = UserService().create_user(email=EMAIL, password=PASSWORD)
        access = AccessService()
        lab = access.create_lab("Test Lab")
        project = access.create_project(lab.id, "Test Project")
        access.add_member(project.id, user.id, "ADMIN")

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


# ---------------------------------------------------------------------
# Restriction and assembly panels
# ---------------------------------------------------------------------


def test_restriction_page_runs(client):
    """The restriction form shows sites, bands, the report, and the analysis."""
    reagent = _seed_reagent()
    sequence = _seed_sequence(reagent.id, text="AAAAGAATTCCCCCGGGGAATTCAAAA")
    _login(client)

    response = client.get(
        f"/sequences/{sequence.id}/restriction?enzymes=EcoRI&topology=linear&max_cuts=&analysis=on"
    )
    assert response.status_code == 200
    assert b"EcoRI" in response.data
    assert b"Bands:" in response.data
    assert b"Band report" in response.data
    assert b"Full analysis" in response.data


def test_restriction_page_shows_errors(client):
    """An unknown enzyme is shown on the page, not raised as a 500."""
    reagent = _seed_reagent()
    sequence = _seed_sequence(reagent.id)
    _login(client)

    response = client.get(f"/sequences/{sequence.id}/restriction?enzymes=NotAnEnzyme&topology=linear")
    assert response.status_code == 200
    assert b'class="error"' in response.data
    assert b"NotAnEnzyme" in response.data


def test_restriction_page_needs_dna(client):
    """A non-DNA sequence is sent back to its detail page."""
    reagent = _seed_reagent()
    sequence = _seed_sequence(reagent.id, text="AUGCAU", sequence_type="RNA")
    _login(client)

    response = client.get(f"/sequences/{sequence.id}/restriction")
    assert response.status_code == 302


def test_assembly_page_runs(client):
    """The assembly form returns the assembled sequence for stored inputs."""
    vector = _seed_reagent()
    vector_sequence = _seed_sequence(vector.id, text="AAAAGAATTCCCCCGGGGAATTCAAAA")
    store = SequenceStoreService()
    store.create_feature(vector_sequence.id, "5' Cloning Site", "EcoRI")
    store.create_feature(vector_sequence.id, "3' Cloning Site", "EcoRI")
    insert = _seed_reagent(name="Insert")
    _seed_sequence(insert.id, text="TTTTGAATTCTTTT")
    _login(client)

    response = client.post(
        f"/sequences/{vector_sequence.id}/assembly",
        data={"insert_id": str(insert.id), "strategy": "non-recombinant"},
    )
    assert response.status_code == 200
    assert b"Result" in response.data
    assert b"non-recombinant" in response.data


def test_assembly_page_validation(client):
    """A missing insert is shown on the form."""
    vector = _seed_reagent()
    vector_sequence = _seed_sequence(vector.id)
    _login(client)

    response = client.post(f"/sequences/{vector_sequence.id}/assembly", data={"strategy": "non-recombinant"})
    assert response.status_code == 200
    assert b"Insert is required." in response.data


def test_restriction_and_assembly_pages_require_login(client):
    """The analysis panels are behind the login guard."""
    assert client.get("/sequences/1/restriction").status_code == 302
    assert client.get("/sequences/1/assembly").status_code == 302
    assert client.get("/sequences/1/frames").status_code == 302
    assert client.get("/sequences/1/vector-map").status_code == 302


# ---------------------------------------------------------------------
# Vector map and reading frames
# ---------------------------------------------------------------------


def test_vector_map_pdf(client):
    """The vector map is returned as a PDF document."""
    reagent = _seed_reagent()
    sequence = _seed_sequence(reagent.id, text="ATGCGCATGCATGCATGC")
    SequenceStoreService().create_feature(sequence.id, "Promoter", "CMV", 1, 6)
    _login(client)

    response = client.get(f"/sequences/{sequence.id}/vector-map")
    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    assert response.data.startswith(b"%PDF")


def test_vector_map_and_frames_need_dna(client):
    """A non-DNA sequence is sent back to its detail page."""
    reagent = _seed_reagent()
    sequence = _seed_sequence(reagent.id, text="AUGCAU", sequence_type="RNA")
    _login(client)

    assert client.get(f"/sequences/{sequence.id}/vector-map").status_code == 302
    assert client.get(f"/sequences/{sequence.id}/frames").status_code == 302


def test_frames_page(client):
    """A long ORF appears in the table and in the legacy report."""
    reagent = _seed_reagent()
    # ATG, 101 codons, stop: 103 residues, over the legacy 100 residue threshold.
    text = "ATG" + "GCT" * 101 + "TAA"
    sequence = _seed_sequence(reagent.id, text=text)
    _login(client)

    response = client.get(f"/sequences/{sequence.id}/frames")
    assert response.status_code == 200
    assert b"Open Reading Frames for" in response.data
    assert b"ORF no. 1" in response.data
    assert b"Length: 103 aa" in response.data
