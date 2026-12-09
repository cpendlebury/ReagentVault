"""Tests for the ReagentVault stored sequence JSON API and service."""

import pytest

from app import create_app
from app.config import TestingConfig
from app.db import db
from app.services import SequenceService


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
    from app.services import UserService

    with app.app_context():
        UserService().create_user(email="sequence-tests@example.com", password="test-password-123")

    test_client = app.test_client()
    login = test_client.post(
        "/api/auth/login",
        json={"email": "sequence-tests@example.com", "password": "test-password-123"},
    )
    assert login.status_code == 200
    return test_client


def _create_reagent(client, name: str = "pLac2") -> dict:
    """Create a reagent type and a reagent through the API, returning the reagent."""
    reagent_type = client.post("/api/reagent-types", json={"name": "Vector"})
    assert reagent_type.status_code == 201
    reagent = client.post(
        "/api/reagents",
        json={"name": name, "reagent_type_id": reagent_type.get_json()["item"]["id"]},
    )
    assert reagent.status_code == 201
    return reagent.get_json()["item"]


def _create_sequence(client, reagent_id: int, **payload) -> dict:
    """Create a sequence through the API and return the JSON item."""
    body = {"sequence_type": "DNA", "sequence": "ATGCGC"}
    body.update(payload)
    response = client.post(f"/api/reagents/{reagent_id}/sequences", json=body)
    assert response.status_code == 201
    return response.get_json()["item"]


# ---------------------------------------------------------------------
# Sequence CRUD
# ---------------------------------------------------------------------


def test_create_and_list_reagent_sequences(client):
    """A stored DNA sequence is returned in the nested list and by identifier."""
    reagent = _create_reagent(client)

    created = _create_sequence(client, reagent["id"])
    assert created["reagent_id"] == reagent["id"]
    assert created["sequence_type"] == "DNA"
    assert created["role"] == "sequence"
    assert created["sequence"] == "ATGCGC"
    assert created["length"] == 6

    listed = client.get(f"/api/reagents/{reagent['id']}/sequences")
    assert listed.status_code == 200
    assert len(listed.get_json()["items"]) == 1

    fetched = client.get(f"/api/sequences/{created['id']}")
    assert fetched.status_code == 200
    assert fetched.get_json()["item"]["id"] == created["id"]


def test_list_sequences_for_unknown_reagent(client):
    """Listing the sequences of an unknown reagent returns 404, not an empty list."""
    response = client.get("/api/reagents/999/sequences")
    assert response.status_code == 404


def test_create_sequence_for_unknown_reagent(client):
    """Creating a sequence for an unknown reagent returns 404."""
    response = client.post("/api/reagents/999/sequences", json={"sequence_type": "DNA", "sequence": "ATGC"})
    assert response.status_code == 404


def test_create_sequence_rejects_invalid_payloads(client):
    """Sequence creation validates type, text, alphabet, and role uniqueness."""
    reagent = _create_reagent(client)

    missing_type = client.post(f"/api/reagents/{reagent['id']}/sequences", json={"sequence": "ATGC"})
    assert missing_type.status_code == 400

    unknown_type = client.post(
        f"/api/reagents/{reagent['id']}/sequences",
        json={"sequence_type": "PEPTIDE", "sequence": "ATGC"},
    )
    assert unknown_type.status_code == 400

    blank = client.post(
        f"/api/reagents/{reagent['id']}/sequences",
        json={"sequence_type": "DNA", "sequence": "   "},
    )
    assert blank.status_code == 400

    bad_char = client.post(
        f"/api/reagents/{reagent['id']}/sequences",
        json={"sequence_type": "DNA", "sequence": "ATGC!"},
    )
    assert bad_char.status_code == 400

    rna_in_dna = client.post(
        f"/api/reagents/{reagent['id']}/sequences",
        json={"sequence_type": "DNA", "sequence": "AUGC"},
    )
    assert rna_in_dna.status_code == 400

    _create_sequence(client, reagent["id"], role="vector")
    duplicate = client.post(
        f"/api/reagents/{reagent['id']}/sequences",
        json={"sequence_type": "DNA", "sequence": "GGGG", "role": "vector"},
    )
    assert duplicate.status_code == 400


def test_sequence_storage_normalises_and_keeps_iupac(client):
    """Whitespace and case are normalized, and IUPAC ambiguity codes are kept."""
    reagent = _create_reagent(client)

    created = _create_sequence(client, reagent["id"], sequence="  at gc\nRY ")
    assert created["sequence"] == "ATGCRY"
    assert created["length"] == 6


def test_create_sequence_accepts_rna_and_protein(client):
    """RNA and protein sequences are stored with their own alphabets."""
    reagent = _create_reagent(client)

    rna = _create_sequence(client, reagent["id"], sequence_type="RNA", sequence="AUGCAU")
    assert rna["sequence_type"] == "RNA"

    protein = _create_sequence(client, reagent["id"], sequence_type="PROTEIN", sequence="MKV*")
    assert protein["sequence_type"] == "PROTEIN"


def test_create_sequence_validates_frame_and_coordinates(client):
    """Frame and coordinate fields are validated when supplied."""
    reagent = _create_reagent(client)

    bad_frame = client.post(
        f"/api/reagents/{reagent['id']}/sequences",
        json={"sequence_type": "PROTEIN", "sequence": "MKV", "frame": 4},
    )
    assert bad_frame.status_code == 400

    half_pair = client.post(
        f"/api/reagents/{reagent['id']}/sequences",
        json={"sequence_type": "PROTEIN", "sequence": "MKV", "start": 3},
    )
    assert half_pair.status_code == 400

    inverted = client.post(
        f"/api/reagents/{reagent['id']}/sequences",
        json={"sequence_type": "PROTEIN", "sequence": "MKV", "start": 9, "end": 3},
    )
    assert inverted.status_code == 400

    created = _create_sequence(client, reagent["id"], sequence_type="PROTEIN", sequence="MKV", frame=1, start=3, end=9)
    assert created["frame"] == 1
    assert created["start"] == 3
    assert created["end"] == 9


def test_update_sequence(client):
    """A stored sequence can be updated partially."""
    reagent = _create_reagent(client)
    created = _create_sequence(client, reagent["id"])

    updated = client.put(f"/api/sequences/{created['id']}", json={"sequence": "GGGCCC", "role": "vector"})
    assert updated.status_code == 200
    body = updated.get_json()["item"]
    assert body["sequence"] == "GGGCCC"
    assert body["role"] == "vector"
    assert body["length"] == 6


def test_update_sequence_rejects_duplicate_role(client):
    """Changing a role to one already used by the same type is refused."""
    reagent = _create_reagent(client)
    _create_sequence(client, reagent["id"], role="sequence")
    second = _create_sequence(client, reagent["id"], role="vector")

    response = client.put(f"/api/sequences/{second['id']}", json={"role": "sequence"})
    assert response.status_code == 400


def test_update_sequence_revalidates_against_new_type(client):
    """Changing the type revalidates the sequence text against the new alphabet."""
    reagent = _create_reagent(client)
    created = _create_sequence(client, reagent["id"], sequence="ACGT")

    response = client.put(f"/api/sequences/{created['id']}", json={"sequence_type": "RNA"})
    assert response.status_code == 400


def test_get_update_and_delete_sequence_not_found(client):
    """Unknown sequence identifiers return 404 from every route."""
    assert client.get("/api/sequences/999").status_code == 404
    assert client.put("/api/sequences/999", json={"role": "vector"}).status_code == 404
    assert client.delete("/api/sequences/999").status_code == 404
    assert client.get("/api/sequences/999/properties").status_code == 404


def test_delete_sequence(client):
    """A stored sequence can be deleted, and is then absent."""
    reagent = _create_reagent(client)
    created = _create_sequence(client, reagent["id"])

    deleted = client.delete(f"/api/sequences/{created['id']}")
    assert deleted.status_code == 204

    assert client.get(f"/api/sequences/{created['id']}").status_code == 404


def test_delete_reagent_cascades_to_sequences(client):
    """Deleting a reagent removes its stored sequences."""
    reagent = _create_reagent(client)
    created = _create_sequence(client, reagent["id"])

    assert client.delete(f"/api/reagents/{reagent['id']}").status_code == 204
    assert client.get(f"/api/sequences/{created['id']}").status_code == 404


# ---------------------------------------------------------------------
# Computed properties
# ---------------------------------------------------------------------


def test_sequence_properties_dna(client):
    """DNA properties include GC, mass, Tm, nearest-neighbour Tm, and reverse complement."""
    reagent = _create_reagent(client)
    text = "ATGCGCATGCGCATGC"
    created = _create_sequence(client, reagent["id"], sequence=text)

    response = client.get(f"/api/sequences/{created['id']}/properties")
    assert response.status_code == 200
    item = response.get_json()["item"]
    assert item["length"] == 16
    properties = item["properties"]
    assert properties["gc"] == 62.5
    assert properties["mw"] == SequenceService.calculate_mw(text)
    assert properties["tm"] == SequenceService.calculate_tm(text)
    assert properties["tm_nn"] == SequenceService.calculate_tm_nn(text)
    assert properties["reverse_complement"] == SequenceService.reverse_complement(text)


def test_sequence_properties_short_dna_omits_tm_nn(client):
    """Nearest-neighbour Tm is omitted below eight bases instead of failing the response."""
    reagent = _create_reagent(client)
    created = _create_sequence(client, reagent["id"], sequence="ATGC")

    response = client.get(f"/api/sequences/{created['id']}/properties")
    assert response.status_code == 200
    properties = response.get_json()["item"]["properties"]
    assert "tm_nn" not in properties
    assert properties["gc"] == 50.0


def test_sequence_properties_ambiguous_dna_returns_400(client):
    """An ambiguous DNA base makes the calculation fail with a useful message."""
    reagent = _create_reagent(client)
    created = _create_sequence(client, reagent["id"], sequence="ACGTN")

    response = client.get(f"/api/sequences/{created['id']}/properties")
    assert response.status_code == 400
    error = response.get_json()["error"]
    assert "Properties for sequence" in error
    assert "N" in error


def test_sequence_properties_rna(client):
    """RNA properties include GC, uridine content, mass, and reverse complement."""
    reagent = _create_reagent(client)
    text = "AUGCAU"
    created = _create_sequence(client, reagent["id"], sequence_type="RNA", sequence=text)

    response = client.get(f"/api/sequences/{created['id']}/properties")
    assert response.status_code == 200
    properties = response.get_json()["item"]["properties"]
    assert properties["gc"] == 33.33
    assert properties["uridine"] == 33.33
    assert properties["mw"] == SequenceService.calculate_mw_rna(text)
    assert properties["reverse_complement"] == SequenceService.reverse_complement_rna(text)


def test_sequence_properties_protein(client):
    """Protein properties report the peptide mass."""
    reagent = _create_reagent(client)
    created = _create_sequence(client, reagent["id"], sequence_type="PROTEIN", sequence="MKV")

    response = client.get(f"/api/sequences/{created['id']}/properties")
    assert response.status_code == 200
    properties = response.get_json()["item"]["properties"]
    assert properties["peptide_mass"] == SequenceService.calculate_peptide_mass("MKV")


def test_sequence_properties_protein_ambiguous_residue_returns_400(client):
    """A residue the mass routine cannot handle returns 400, while X reports zero."""
    reagent = _create_reagent(client)

    stored_x = _create_sequence(client, reagent["id"], sequence_type="PROTEIN", sequence="MKX")
    response_x = client.get(f"/api/sequences/{stored_x['id']}/properties")
    assert response_x.status_code == 200
    assert response_x.get_json()["item"]["properties"]["peptide_mass"] == 0.0

    stored_j = _create_sequence(client, reagent["id"], sequence_type="PROTEIN", sequence="MKJ", role="second")
    response_j = client.get(f"/api/sequences/{stored_j['id']}/properties")
    assert response_j.status_code == 400
