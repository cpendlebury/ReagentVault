"""Tests for the ReagentVault stored sequence JSON API and service."""

import io

import pytest
from Bio import SeqIO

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
    from app.services import AccessService, UserService

    with app.app_context():
        UserService().create_user(email="sequence-tests@example.com", password="test-password-123")
        access = AccessService()
        lab = access.create_lab("Test Lab")
        project = access.create_project(lab.id, "Test Project")
        access.add_member(lab.id, UserService().get_user_by_email("sequence-tests@example.com").id, "ADMIN")
        UserService().set_user_role(UserService().get_user_by_email("sequence-tests@example.com").id, "ADMIN")

    test_client = app.test_client()
    login = test_client.post(
        "/api/auth/login",
        json={"email": "sequence-tests@example.com", "password": "test-password-123"},
    )
    assert login.status_code == 200
    return test_client


def _create_reagent(client, name: str = "pLac2") -> dict:
    """Create a reagent through the API, reusing the Vector type when present."""
    types = client.get("/api/reagent-types").get_json()["items"]
    existing = [item for item in types if item["name"].lower() == "vector"]
    if existing:
        reagent_type_id = existing[0]["id"]
    else:
        reagent_type = client.post("/api/reagent-types", json={"name": "Vector"})
        assert reagent_type.status_code == 201
        reagent_type_id = reagent_type.get_json()["item"]["id"]

    reagent = client.post(
        "/api/reagents",
        json={"name": name, "reagent_type_id": reagent_type_id},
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


# ---------------------------------------------------------------------
# Sequence features
# ---------------------------------------------------------------------


def _create_feature(client, sequence_id: int, **payload) -> dict:
    """Create a feature through the API and return the JSON item."""
    body = {"type": "Promoter", "name": "CMV", "start": 10, "end": 20}
    body.update(payload)
    response = client.post(f"/api/sequences/{sequence_id}/features", json=body)
    assert response.status_code == 201
    return response.get_json()["item"]


def test_create_and_list_features(client):
    """A feature is stored on a sequence, listed, and fetched by identifier."""
    reagent = _create_reagent(client)
    sequence = _create_sequence(client, reagent["id"])

    created = _create_feature(
        client,
        sequence["id"],
        descriptor_type="Expression System",
        descriptor_name="Mammalian",
    )
    assert created["sequence_id"] == sequence["id"]
    assert created["type"] == "Promoter"
    assert created["name"] == "CMV"
    assert created["size"] == 10

    listed = client.get(f"/api/sequences/{sequence['id']}/features")
    assert listed.status_code == 200
    assert len(listed.get_json()["items"]) == 1

    fetched = client.get(f"/api/features/{created['id']}")
    assert fetched.status_code == 200
    assert fetched.get_json()["item"]["descriptor_name"] == "Mammalian"


def test_feature_for_unknown_sequence(client):
    """Listing or creating features for an unknown sequence returns 404."""
    assert client.get("/api/sequences/999/features").status_code == 404
    assert client.post("/api/sequences/999/features", json={"type": "Promoter"}).status_code == 404


def test_feature_type_is_canonicalised(client):
    """Feature type matching is case insensitive and stores the taxonomy spelling."""
    reagent = _create_reagent(client)
    sequence = _create_sequence(client, reagent["id"])

    created = _create_feature(client, sequence["id"], type="promoter")
    assert created["type"] == "Promoter"


def test_feature_type_must_match_sequence_type(client):
    """Feature types follow the taxonomy of the sequence type."""
    reagent = _create_reagent(client)
    dna = _create_sequence(client, reagent["id"])
    protein = _create_sequence(client, reagent["id"], sequence_type="PROTEIN", sequence="MKV")
    rna = _create_sequence(client, reagent["id"], sequence_type="RNA", sequence="AUGC")

    assert _create_feature(client, dna["id"], type="Tag")["type"] == "Tag"
    assert _create_feature(client, protein["id"], type="Tag")["type"] == "Tag"

    wrong = client.post(f"/api/sequences/{protein['id']}/features", json={"type": "Promoter"})
    assert wrong.status_code == 400

    no_rna_taxonomy = client.post(f"/api/sequences/{rna['id']}/features", json={"type": "Tag"})
    assert no_rna_taxonomy.status_code == 400


def test_feature_positions_and_direction_are_validated(client):
    """Feature coordinates must be a zero pair or an ordered positive pair."""
    reagent = _create_reagent(client)
    sequence = _create_sequence(client, reagent["id"])

    inverted = client.post(
        f"/api/sequences/{sequence['id']}/features",
        json={"type": "Promoter", "start": 20, "end": 10},
    )
    assert inverted.status_code == 400

    half_pair = client.post(
        f"/api/sequences/{sequence['id']}/features",
        json={"type": "Promoter", "start": 0, "end": 10},
    )
    assert half_pair.status_code == 400

    negative = client.post(
        f"/api/sequences/{sequence['id']}/features",
        json={"type": "Promoter", "start": -1, "end": 10},
    )
    assert negative.status_code == 400

    bad_direction = client.post(
        f"/api/sequences/{sequence['id']}/features",
        json={"type": "Promoter", "start": 1, "end": 10, "direction": "sideways"},
    )
    assert bad_direction.status_code == 400

    unresolved = _create_feature(client, sequence["id"], start=0, end=0, direction="reverse")
    assert unresolved["start"] == 0
    assert unresolved["end"] == 0
    assert unresolved["direction"] == "reverse"


def test_duplicate_feature_is_rejected(client):
    """The identical feature cannot be stored twice on one sequence."""
    reagent = _create_reagent(client)
    sequence = _create_sequence(client, reagent["id"])

    _create_feature(client, sequence["id"])
    duplicate = client.post(f"/api/sequences/{sequence['id']}/features", json={"type": "Promoter", "name": "CMV", "start": 10, "end": 20})
    assert duplicate.status_code == 400


def test_update_feature(client):
    """A feature can be partially updated."""
    reagent = _create_reagent(client)
    sequence = _create_sequence(client, reagent["id"])
    created = _create_feature(client, sequence["id"])

    updated = client.put(f"/api/features/{created['id']}", json={"name": "EF1a", "start": 30, "end": 40})
    assert updated.status_code == 200
    body = updated.get_json()["item"]
    assert body["name"] == "EF1a"
    assert body["start"] == 30
    assert body["size"] == 10


def test_update_feature_rejects_duplicate(client):
    """Updating a feature onto an existing one is refused."""
    reagent = _create_reagent(client)
    sequence = _create_sequence(client, reagent["id"])
    _create_feature(client, sequence["id"])
    second = _create_feature(client, sequence["id"], name="EF1a")

    response = client.put(f"/api/features/{second['id']}", json={"name": "CMV"})
    assert response.status_code == 400


def test_get_update_and_delete_feature_not_found(client):
    """Unknown feature identifiers return 404 from every route."""
    assert client.get("/api/features/999").status_code == 404
    assert client.put("/api/features/999", json={"name": "x"}).status_code == 404
    assert client.delete("/api/features/999").status_code == 404


def test_delete_feature(client):
    """A feature can be deleted, and is then absent."""
    reagent = _create_reagent(client)
    sequence = _create_sequence(client, reagent["id"])
    created = _create_feature(client, sequence["id"])

    assert client.delete(f"/api/features/{created['id']}").status_code == 204
    assert client.get(f"/api/features/{created['id']}").status_code == 404


def test_delete_sequence_cascades_features(client):
    """Deleting a sequence removes its features."""
    reagent = _create_reagent(client)
    sequence = _create_sequence(client, reagent["id"])
    feature = _create_feature(client, sequence["id"])

    assert client.delete(f"/api/sequences/{sequence['id']}").status_code == 204
    assert client.get(f"/api/features/{feature['id']}").status_code == 404


def test_service_features_converts_to_value_objects(client):
    """Stored features convert to the pure service value objects."""
    from app.services import SequenceStoreService

    reagent = _create_reagent(client)
    sequence = _create_sequence(client, reagent["id"])
    _create_feature(client, sequence["id"], type="5' Cloning Site", name="EcoRI", start=1, end=6)

    converted = SequenceStoreService().service_features(sequence["id"])
    assert len(converted) == 1
    feature = converted[0]
    assert feature.get_feature_type() == "5' Cloning Site"
    assert feature.get_feature_name() == "EcoRI"
    assert feature.get_feature_start() == 1
    assert feature.get_feature_end() == 6
    assert feature.get_feature_size() == 5


# ---------------------------------------------------------------------
# Vector assembly preview
# ---------------------------------------------------------------------

_LOXP = "ATAACTTCGTATAGCATACATTATACGAAGTTAT"


def _create_vector_with_sites(client, sequence_text: str, five_prime: str, three_prime: str) -> dict:
    """Create a reagent with a DNA sequence and the two cloning site features."""
    reagent = _create_reagent(client)
    sequence = _create_sequence(client, reagent["id"], sequence=sequence_text)
    _create_feature(client, sequence["id"], type="5' Cloning Site", name=five_prime, start=1, end=6)
    _create_feature(client, sequence["id"], type="3' Cloning Site", name=three_prime, start=7, end=12)
    return reagent


def _create_insert(client, sequence_text: str) -> dict:
    """Create a reagent holding an insert DNA sequence."""
    reagent = _create_reagent(client, name="Insert")
    _create_sequence(client, reagent["id"], sequence=sequence_text)
    return reagent


def test_assembly_inputs_reports_stored_sites_and_linkers(client):
    """Assembly inputs come from the DNA sequence and the site and linker features."""
    vector = _create_vector_with_sites(client, "AAAAGAATTCCCCCGGATCCAAAA", "EcoRI", "BamHI")
    sequence_id = client.get(f"/api/reagents/{vector['id']}/sequences").get_json()["items"][0]["id"]
    _create_feature(client, sequence_id, type="5' Linker", name="GGGG")
    _create_feature(client, sequence_id, type="3' Linker", name="CCCC")

    response = client.get(f"/api/reagents/{vector['id']}/assembly-inputs")
    assert response.status_code == 200
    item = response.get_json()["item"]
    assert item["sequence"] == "AAAAGAATTCCCCCGGATCCAAAA"
    assert item["five_prime_site"] == "EcoRI"
    assert item["three_prime_site"] == "BamHI"
    assert item["five_prime_linker"] == "GGGG"
    assert item["three_prime_linker"] == "CCCC"


def test_assembly_inputs_requires_a_dna_sequence(client):
    """A reagent without a DNA sequence cannot supply assembly inputs."""
    reagent = _create_reagent(client)

    response = client.get(f"/api/reagents/{reagent['id']}/assembly-inputs")
    assert response.status_code == 400

    assert client.get("/api/reagents/999/assembly-inputs").status_code == 404


def test_assembly_inputs_refuses_duplicate_site_types(client):
    """Two features of the same cloning site type cannot be resolved."""
    vector = _create_vector_with_sites(client, "AAAAGAATTCCCCCGGATCCAAAA", "EcoRI", "BamHI")
    sequence_id = client.get(f"/api/reagents/{vector['id']}/sequences").get_json()["items"][0]["id"]
    _create_feature(client, sequence_id, type="5' Cloning Site", name="HindIII", start=20, end=25)

    response = client.get(f"/api/reagents/{vector['id']}/assembly-inputs")
    assert response.status_code == 400
    assert "5' Cloning Site" in response.get_json()["error"]


def test_assemble_non_recombinant_vector(client):
    """Non-recombinant assembly uses the stored sequence and sites."""
    vector_text = "AAAAGAATTCCCCCGGGGAATTCAAAA"
    insert_text = "TTTTGAATTCTTTT"
    vector = _create_vector_with_sites(client, vector_text, "EcoRI", "EcoRI")
    insert = _create_insert(client, insert_text)

    response = client.post(
        f"/api/reagents/{vector['id']}/assembly",
        json={"insert_id": insert["id"], "strategy": "non-recombinant"},
    )
    assert response.status_code == 200
    item = response.get_json()["item"]
    assert item["strategy"] == "non-recombinant"
    assert item["sequence"] == SequenceService.construct_non_recombinant_vector(
        vector_text, insert_text, "EcoRI", "EcoRI"
    )
    assert item["length"] == len(item["sequence"])


def test_assemble_hybrid_vector_with_overrides(client):
    """Hybrid assembly accepts explicit site pairs and linker overrides."""
    vector_text = "AAAAGAATTCCCCCGGATCCAAAA"
    insert_text = "TTTTGGATCCGGG"
    vector = _create_vector_with_sites(client, vector_text, "EcoRI", "BamHI")
    insert = _create_insert(client, insert_text)

    response = client.post(
        f"/api/reagents/{vector['id']}/assembly",
        json={
            "insert_id": insert["id"],
            "strategy": "hybrid",
            "five_prime_site": ["EcoRI", "MfeI"],
            "three_prime_site": "BamHI",
            "five_prime_linker": "GGGG",
        },
    )
    assert response.status_code == 200
    item = response.get_json()["item"]
    assert item["sequence"] == SequenceService.construct_hybrid_vector(
        vector_text, insert_text, ("EcoRI", "MfeI"), "BamHI", "GGGG", ""
    )
    assert item["sequence"].count("GGGG") >= 1


def test_assemble_recombination_vector(client):
    """Recombination assembly uses the LoxP sites of the stored sequences."""
    parent_text = "AAAA" + _LOXP + "CCCC"
    insert_parent_text = "GGGG" + _LOXP + "TTTT" + _LOXP + "AAAA"
    parent = _create_insert(client, parent_text)
    insert_parent = _create_insert(client, insert_parent_text)

    response = client.post(
        f"/api/reagents/{parent['id']}/assembly",
        json={"insert_id": insert_parent["id"], "strategy": "recombination"},
    )
    assert response.status_code == 200
    item = response.get_json()["item"]
    assert item["sequence"] == SequenceService.construct_recombination_vector(parent_text, insert_parent_text)
    assert item["sequence"].startswith("AAAA" + _LOXP)
    assert item["sequence"].endswith(_LOXP + "CCCC")


def test_assemble_vector_rejects_invalid_requests(client):
    """Unknown strategy, bad ids, missing sites, and bad flags return 400."""
    vector = _create_vector_with_sites(client, "AAAAGAATTCCCCCGGATCCAAAA", "EcoRI", "BamHI")
    insert = _create_insert(client, "TTTTGGATCCGGG")
    empty_reagent = _create_reagent(client, name="No sequence")

    unknown_strategy = client.post(
        f"/api/reagents/{vector['id']}/assembly",
        json={"insert_id": insert["id"], "strategy": "magic"},
    )
    assert unknown_strategy.status_code == 400

    missing_insert = client.post(
        f"/api/reagents/{vector['id']}/assembly",
        json={"strategy": "non-recombinant"},
    )
    assert missing_insert.status_code == 400

    insert_without_sequence = client.post(
        f"/api/reagents/{vector['id']}/assembly",
        json={"insert_id": empty_reagent["id"], "strategy": "non-recombinant"},
    )
    assert insert_without_sequence.status_code == 400

    bad_flag = client.post(
        f"/api/reagents/{vector['id']}/assembly",
        json={"insert_id": insert["id"], "strategy": "non-recombinant", "reverse_insert": "yes"},
    )
    assert bad_flag.status_code == 400

    assert client.post(
        "/api/reagents/999/assembly",
        json={"insert_id": insert["id"], "strategy": "non-recombinant"},
    ).status_code == 404

    no_sites = _create_sequence(client, empty_reagent["id"])
    assert no_sites["id"] is not None
    missing_sites = client.post(
        f"/api/reagents/{empty_reagent['id']}/assembly",
        json={"insert_id": insert["id"], "strategy": "non-recombinant"},
    )
    assert missing_sites.status_code == 400


# ---------------------------------------------------------------------
# Restriction analysis and exports
# ---------------------------------------------------------------------


def test_restriction_sites_and_bands(client):
    """Restriction sites and bands are computed for linear and circular molecules."""
    reagent = _create_reagent(client)
    text = "AAAAGAATTCCCCCGGGGAATTCAAAA"
    created = _create_sequence(client, reagent["id"], sequence=text)

    linear = client.get(f"/api/sequences/{created['id']}/restriction-sites?enzyme=EcoRI")
    assert linear.status_code == 200
    linear_item = linear.get_json()["item"]
    assert linear_item["sites"]["EcoRI"]
    assert linear_item["bands"] == SequenceService.calculate_digest_bands(text, True, ["EcoRI"])
    assert sum(linear_item["bands"]) == len(text)
    assert linear_item["linear"] is True

    circular = client.get(f"/api/sequences/{created['id']}/restriction-sites?enzyme=EcoRI&linear=false")
    assert circular.status_code == 200
    circular_item = circular.get_json()["item"]
    assert circular_item["bands"] == SequenceService.calculate_digest_bands(text, False, ["EcoRI"])
    assert circular_item["linear"] is False


def test_restriction_endpoints_reject_invalid_input(client):
    """Unknown enzymes, non-DNA sequences, and bad flags return 400."""
    reagent = _create_reagent(client)
    dna = _create_sequence(client, reagent["id"], sequence="AAAAGAATTCCCCC")
    rna = _create_sequence(client, reagent["id"], sequence_type="RNA", sequence="AAAAGAAUUCCCCC")

    unknown_enzyme = client.get(f"/api/sequences/{dna['id']}/restriction-sites?enzyme=NotAnEnzyme")
    assert unknown_enzyme.status_code == 400

    not_dna = client.get(f"/api/sequences/{rna['id']}/restriction-sites")
    assert not_dna.status_code == 400

    bad_flag = client.get(f"/api/sequences/{dna['id']}/restriction-sites?linear=maybe")
    assert bad_flag.status_code == 400


def test_restriction_map_report(client):
    """The band report matches the pure routine and needs an enzyme."""
    reagent = _create_reagent(client)
    text = "AAAAGAATTCCCCCGGGGAATTCAAAA"
    created = _create_sequence(client, reagent["id"], sequence=text)

    response = client.get(f"/api/sequences/{created['id']}/restriction-map?enzyme=EcoRI")
    assert response.status_code == 200
    content = response.get_json()["item"]["content"]
    assert content == SequenceService.find_restriction_map_report(str(reagent["id"]), text, ["EcoRI"])

    missing_enzyme = client.get(f"/api/sequences/{created['id']}/restriction-map")
    assert missing_enzyme.status_code == 400


def test_restriction_analysis_text(client):
    """The full analysis names the reagent and honours max_cuts."""
    reagent = _create_reagent(client)
    created = _create_sequence(client, reagent["id"], sequence="AAAAGAATTCCCCCGGGGAATTCAAAA")

    response = client.get(f"/api/sequences/{created['id']}/restriction-analysis?max_cuts=3")
    assert response.status_code == 200
    content = response.get_json()["item"]["content"]
    assert "Restriction analysis for " + str(reagent["id"]) in content

    bad_cap = client.get(f"/api/sequences/{created['id']}/restriction-analysis?max_cuts=abc")
    assert bad_cap.status_code == 400

    zero_cap = client.get(f"/api/sequences/{created['id']}/restriction-analysis?max_cuts=0")
    assert zero_cap.status_code == 400


def test_genbank_export(client):
    """The GenBank export of a stored vector parses with Biopython."""
    reagent = _create_reagent(client)
    text = "ATGCGCATGCGCATGC"
    created = _create_sequence(client, reagent["id"], sequence=text)
    _create_feature(client, created["id"], type="Promoter", name="CMV", start=1, end=6)

    response = client.get(f"/api/sequences/{created['id']}/export/genbank")
    assert response.status_code == 200
    content = response.get_json()["item"]["content"]
    assert content.startswith("LOCUS")
    assert content.endswith("//\n")

    parsed = SeqIO.read(io.StringIO(content), "genbank")
    assert str(parsed.seq).upper() == text
    assert any(feature.type == "promoter" for feature in parsed.features)


def test_genbank_export_requires_dna(client):
    """GenBank export refuses an RNA sequence."""
    reagent = _create_reagent(client)
    created = _create_sequence(client, reagent["id"], sequence_type="RNA", sequence="AUGCAU")

    response = client.get(f"/api/sequences/{created['id']}/export/genbank")
    assert response.status_code == 400


def test_fasta_export_dna_rna_protein(client):
    """FASTA export names the sequence and parses for each sequence type."""
    reagent = _create_reagent(client)
    dna = _create_sequence(client, reagent["id"], sequence="ATGCGC")

    dna_response = client.get(f"/api/sequences/{dna['id']}/export/fasta")
    assert dna_response.status_code == 200
    dna_content = dna_response.get_json()["item"]["content"]
    assert dna_content.startswith(f">{reagent['id']}: {reagent['name']}; length 6")
    assert SeqIO.read(io.StringIO(dna_content), "fasta").seq == "ATGCGC"

    rna = _create_sequence(client, reagent["id"], sequence_type="RNA", sequence="AUGCAU")
    rna_content = client.get(f"/api/sequences/{rna['id']}/export/fasta").get_json()["item"]["content"]
    assert "length 6" in rna_content
    assert SeqIO.read(io.StringIO(rna_content), "fasta").seq == "AUGCAU"

    protein = _create_sequence(
        client,
        reagent["id"],
        sequence_type="PROTEIN",
        sequence="MKV",
        frame=1,
        start=3,
        end=9,
    )
    protein_content = client.get(f"/api/sequences/{protein['id']}/export/fasta").get_json()["item"]["content"]
    assert "at nt 3-9" in protein_content
    assert SeqIO.read(io.StringIO(protein_content), "fasta").seq == "MKV"


def test_restriction_and_export_routes_not_found(client):
    """Every restriction and export route returns 404 for an unknown sequence."""
    assert client.get("/api/sequences/999/restriction-sites").status_code == 404
    assert client.get("/api/sequences/999/restriction-map?enzyme=EcoRI").status_code == 404
    assert client.get("/api/sequences/999/restriction-analysis").status_code == 404
    assert client.get("/api/sequences/999/export/genbank").status_code == 404
    assert client.get("/api/sequences/999/export/fasta").status_code == 404
