"""Tests for the ReagentVault sequence service.

Two kinds of test live here. Regression tests pin values produced by the
legacy formulas, so a change to the arithmetic is caught. Cross-check tests
compare against Biopython, an independent implementation, so a wrong
convention or a transcription error is caught even if the regression values
were also wrong.
"""

import math
import random
import re

import pytest
from Bio.Seq import Seq
from Bio.SeqUtils import MeltingTemp, molecular_weight
from Bio.Restriction import AllEnzymes, BstXI, EcoRI

from app.services.sequence_service import (
    DNA_FEATURE_TYPES,
    _LOXP_SEQUENCE as _LOXP,
    _TRIPLET_TABLE as _CODON_TABLE,
    VectorConstructionError,
    _cloning_enzyme,
    _feature_overlap_label,
    PROTEIN_FEATURE_TYPES,
    RNA_FEATURE_TYPES,
    SequenceFeature,
    SequenceService,
)
from app.services.sequence_service import ProteinSequence

HPO3_MASS = 79.97


def _random_dna(rng: random.Random, length: int) -> str:
    """Return a random unambiguous DNA string of the given length."""
    return "".join(rng.choice("ACGT") for _ in range(length))


# ---------------------------------------------------------------------
# Regression tests (legacy formulas)
# ---------------------------------------------------------------------


def test_reverse_complement():
    """The reverse complement is computed via Biopython and lower cased."""
    assert SequenceService.reverse_complement("ATGC") == "gcat"
    assert SequenceService.reverse_complement("ATGCAT") == "atgcat"
    assert SequenceService.reverse_complement("") == ""


def test_calculate_mw_regression():
    """The molecular weight is the weighted base sum minus the correction."""
    assert SequenceService.calculate_mw("ATGC") == 1173.83
    assert SequenceService.calculate_mw("ATGCATGCAT") == 3027.04
    assert SequenceService.calculate_mw("") == -1


def test_calculate_tm_regression():
    """The legacy Tm uses the Wallace rule below 14 bases."""
    assert SequenceService.calculate_tm("ATGC") == 12
    assert SequenceService.calculate_tm("ATGCATGCAT") == 28
    assert SequenceService.calculate_tm("") == -1


def test_calculate_tm_long_formula_regression():
    """The legacy Tm uses the Marmur-style formula from 14 bases upward."""
    assert SequenceService.calculate_tm("ATGCATGCATGCATGCATGC") == 51.78


def test_calculate_gc():
    """The GC content is reported as a percentage rounded to two decimals."""
    assert SequenceService.calculate_gc("ATGCATGC") == 50.0
    assert SequenceService.calculate_gc("") == 0


def test_squeeze_filters_to_nucleotides():
    """Only nucleotide characters survive squeezing."""
    assert SequenceService.squeeze("ATGC N") == "ATGCN"
    assert SequenceService.squeeze("atgn") == "atgn"


def test_translate_all_returns_longest_orf():
    """The longest ORF across frames wins for a closed translation."""
    result = SequenceService.translate_all("ATGAAATAA", "closed with atg")
    assert result is not None
    assert result.get_sequence() == "MK*"
    assert result.get_seq_start() == 1
    assert result.get_seq_end() == 9
    assert result.frame == 1


# ---------------------------------------------------------------------
# Cross-checks against Biopython (independent implementation)
# ---------------------------------------------------------------------


def test_codon_table_matches_biopython_translation():
    """Every codon translates to the same residue as Biopython's standard table."""
    for codon, residue in _CODON_TABLE.items():
        assert str(Seq(codon).translate()) == residue, codon


def test_translation_matches_biopython_for_random_sequences():
    """Frame one translation of random sequences matches Biopython exactly."""
    rng = random.Random(20260301)
    for length in (30, 60, 150, 300):
        seq = _random_dna(rng, length)
        whole_codons = seq[: len(seq) // 3 * 3]
        expected = str(Seq(whole_codons).translate())
        ours = "".join(_CODON_TABLE[whole_codons[i : i + 3]] for i in range(0, len(whole_codons), 3))
        assert ours == expected


def test_peptide_mass_matches_biopython():
    """Peptide mass agrees with Biopython to within rounding."""
    for protein in ("MKT", "MKTAYIAKQR", "ACDEFGHIKLMNPQRSTVWY"):
        ours = SequenceService.calculate_peptide_mass(protein)
        expected = molecular_weight(protein, "protein") / 1000
        assert ours == pytest.approx(expected, abs=0.0005), protein


def test_dna_mass_differs_from_biopython_by_one_hpo3():
    """Our 5' hydroxyl mass differs from Biopython's 5' phosphate mass by HPO3."""
    for seq in ("ATGC", "ATGCATGCAT", "GGTTTCCAA"):
        ours = SequenceService.calculate_mw(seq)
        biopython = molecular_weight(seq, "DNA")
        assert biopython - ours == pytest.approx(HPO3_MASS, abs=0.05), seq


def test_wallace_tm_matches_biopython_below_fourteen_bases():
    """The short form matches Biopython's Wallace rule."""
    rng = random.Random(7)
    for length in range(2, 14):
        seq = _random_dna(rng, length)
        assert SequenceService.calculate_tm(seq) == pytest.approx(
            round(MeltingTemp.Tm_Wallace(seq), 2), abs=0.01
        ), seq


def test_nearest_neighbour_tm_matches_biopython_under_same_conditions():
    """The nearest-neighbour Tm matches Biopython's Tm_NN with the same conditions."""
    seq = "GGCGCGCGCGCGCGCGCGCGCGCG"
    expected = round(MeltingTemp.Tm_NN(seq, Na=50, dnac1=250, dnac2=0), 2)
    assert SequenceService.calculate_tm_nn(seq) == expected


def test_legacy_long_tm_is_flagged_as_inaccurate_for_gc_rich_oligo():
    """The legacy long formula sits well below nearest-neighbour for a GC-rich oligo.

    This documents the known limitation rather than asserting correctness.
    """
    seq = "GGCGCGCGCGCGCGCGCGCGCGCG"
    legacy = SequenceService.calculate_tm(seq)
    nearest_neighbour = SequenceService.calculate_tm_nn(seq)
    assert nearest_neighbour - legacy > 5


# ---------------------------------------------------------------------
# Ambiguity and validation rules
# ---------------------------------------------------------------------


@pytest.mark.parametrize("method", ["calculate_mw", "calculate_tm", "calculate_tm_nn", "calculate_gc"])
def test_ambiguous_bases_are_rejected(method):
    """Mass, GC, and Tm functions refuse N rather than returning wrong values."""
    with pytest.raises(ValueError):
        getattr(SequenceService, method)("ATGNNNCATGGA")


def test_whitespace_is_ignored_in_dna_calculations():
    """Line breaks from pasted sequences do not affect the result."""
    assert SequenceService.calculate_mw("ATG\nC\n") == SequenceService.calculate_mw("ATGC")


def test_nearest_neighbour_tm_rejects_very_short_sequences():
    """Very short sequences are refused because Tm_NN is meaningless there."""
    with pytest.raises(ValueError):
        SequenceService.calculate_tm_nn("ATGC")


def test_peptide_mass_rejects_unknown_characters():
    """Characters that are not amino acids raise rather than being dropped."""
    with pytest.raises(ValueError):
        SequenceService.calculate_peptide_mass("MK1T")


def test_peptide_mass_stops_at_stop_symbol():
    """Residues after the first stop symbol do not contribute to the mass."""
    assert SequenceService.calculate_peptide_mass("MKT*AAA") == SequenceService.calculate_peptide_mass("MKT*")


def test_peptide_mass_with_unknown_residue_is_zero():
    """A sequence containing X returns zero, as in the legacy code."""
    assert SequenceService.calculate_peptide_mass("MXT") == 0.0


# ---------------------------------------------------------------------
# ORF scanning (legacy findVectorORFs)
# ---------------------------------------------------------------------


def test_find_vector_ors_returns_single_long_orf():
    """findVectorORFs returns one ORF for a sequence with a long ATG start."""
    sequence = "ATG" + "GCT" * 119 + "TAA"
    results = SequenceService.find_vector_ors(sequence, 1)
    assert len(results) == 1
    result = results[0]
    assert result.get_sequence() == "M" + "A" * 119 + "*"
    assert result.get_seq_start() == 1
    assert result.get_seq_end() == 363
    assert result.frame == 1


def test_find_vector_ors_returns_no_orf_for_short_peptide():
    """findVectorORFs skips ORFs that are not longer than the legacy threshold."""
    sequence = "ATG" + "GCT" * 20 + "TAA"
    results = SequenceService.find_vector_ors(sequence, 1)
    assert results == []


# ---------------------------------------------------------------------
# Sequence features and annotations
# ---------------------------------------------------------------------


def test_sequence_feature_defaults():
    """A default feature has no type or name and the forward direction."""
    feature = SequenceFeature()
    assert feature.get_feature_type() == ""
    assert feature.get_feature_name() == ""
    assert feature.get_feature_start() == 0
    assert feature.get_feature_end() == 0
    assert feature.get_feature_direction() == "forward"
    assert feature.get_feature_size() == 0
    assert feature.get_feature_descriptor_type() == ""
    assert feature.get_feature_descriptor_name() == ""


def test_sequence_feature_overloaded_constructor():
    """The overloaded constructor assigns type, name, coordinates, direction, and descriptors."""
    feature = SequenceFeature("Promoter", "lacO1", 100, 200, "reverse", "Expression System", "E. coli")
    assert feature.get_feature_type() == "Promoter"
    assert feature.get_feature_name() == "lacO1"
    assert feature.get_feature_start() == 100
    assert feature.get_feature_end() == 200
    assert feature.get_feature_direction() == "reverse"
    assert feature.get_feature_descriptor_type() == "Expression System"
    assert feature.get_feature_descriptor_name() == "E. coli"


def test_sequence_feature_size_is_absolute_coordinate_difference():
    """The feature size is the absolute difference between end and start, as in the legacy code."""
    assert SequenceFeature("Tag", "GFP", 5, 9).get_feature_size() == 4
    assert SequenceFeature("Tag", "GFP", 5, 5).get_feature_size() == 0


def test_sequence_feature_to_dict_carries_all_fields():
    """The feature serializes to a dictionary with type, name, coordinates, direction, size, and descriptors."""
    feature = SequenceFeature("Promoter", "lacO1", 100, 200, "reverse", "Expression System", "E. coli")
    assert feature.to_dict() == {
        "type": "Promoter",
        "name": "lacO1",
        "start": 100,
        "end": 200,
        "direction": "reverse",
        "size": 100,
        "descriptor_type": "Expression System",
        "descriptor_name": "E. coli",
    }


def test_protein_sequence_carries_legacy_default_features():
    """A translation result carries the legacy default protein features."""
    result = ProteinSequence("MK*", 1, 1, 4, 100.0)
    assert [feature.get_feature_type() for feature in result.features] == ["Cleavage Site", "Miscellaneous", "Tag"]


def test_protein_sequence_accepts_custom_features():
    """A translation result can carry caller supplied features."""
    feature = SequenceFeature("Promoter", "lacO1", 10, 20, "forward")
    result = ProteinSequence("MK*", 1, 1, 4, 100.0, features=[feature])
    assert result.features == [feature]


def test_dna_feature_types_are_the_legacy_list():
    """The DNA feature taxonomy carries the cloning sites, linkers, inserts, and expression features."""
    for feature_type in (
        "5' Cloning Site",
        "3' Cloning Site",
        "5' Linker",
        "3' Linker",
        "cDNA",
        "Cleavage Site",
        "Intron",
        "Miscellaneous",
        "Origin of Replication",
        "PolyA Tail",
        "Promoter",
        "Restriction Site",
        "Selectable Marker",
        "Tag",
        "Transcription Terminator",
    ):
        assert feature_type in DNA_FEATURE_TYPES


def test_protein_and_rna_feature_types_are_defined():
    """The protein feature defaults and the RNA feature list are defined."""
    assert PROTEIN_FEATURE_TYPES == ("Cleavage Site", "Miscellaneous", "Tag")
    assert RNA_FEATURE_TYPES == ()


# ---------------------------------------------------------------------
# Vector frames and construction
# ---------------------------------------------------------------------


def test_find_vector_frames_returns_forward_orf():
    """findAllFrames returns the forward oriented ORF of a vector."""
    sequence = "ATG" + "GCT" * 119 + "TAA"
    frames = SequenceService.find_vector_frames(sequence)
    assert len(frames) == 1
    frame = frames[0]
    assert frame.get_orientation() == "forward"
    assert frame.get_frame() == 1
    assert frame.get_sequence() == "M" + "A" * 119 + "*"
    assert frame.get_seq_start() == 1
    assert frame.get_seq_end() == 363


def test_find_vector_frames_returns_reverse_orf_with_legacy_coordinates():
    """Reverse oriented frames use the legacy start and stop coordinate swap."""
    sequence = SequenceService.reverse_complement("ATG" + "GCT" * 119 + "TAA")
    frames = SequenceService.find_vector_frames(sequence)
    assert len(frames) == 1
    frame = frames[0]
    assert frame.get_orientation() == "reverse"
    assert frame.get_frame() == 1
    assert frame.get_sequence() == "M" + "A" * 119 + "*"
    assert frame.get_seq_start() == 363
    assert frame.get_seq_end() == 1


def test_find_vector_frames_returns_no_frames_for_short_sequence():
    """findAllFrames returns no frames when no ORF reaches the legacy threshold."""
    assert SequenceService.find_vector_frames("ATGAAATAA") == []


# ---------------------------------------------------------------------
# Restriction analysis (legacy restriction analysis)
# ---------------------------------------------------------------------


def test_find_restriction_sites_linear_single_cut():
    """EcoRI cuts a single GAATTC site at the first base of the 3' fragment."""
    assert SequenceService.find_restriction_sites("GAATTC", linear=True, enzymes=["EcoRI"]) == {"EcoRI": [2]}


def test_find_restriction_sites_linear_multiple_cuts():
    """EcoRI reports both cutting positions of a linear sequence with two sites."""
    assert SequenceService.find_restriction_sites("GAATTCGAATTC", linear=True, enzymes=["EcoRI"]) == {"EcoRI": [2, 8]}


def test_find_restriction_sites_circular_searches_across_boundary():
    """A circular vector is searched across the boundary between last and first base."""
    assert SequenceService.find_restriction_sites("CCGGAATT", linear=False, enzymes=["EcoRI"]) == {"EcoRI": [5]}
    assert SequenceService.find_restriction_sites("GAATTCGAATTC", linear=False, enzymes=["EcoRI"]) == {"EcoRI": [2, 8]}


def test_find_restriction_sites_honours_degenerate_site():
    """A degenerate recognition site is matched by the ambiguous enzyme."""
    assert SequenceService.find_restriction_sites("CCANNNNNNTGG", linear=True, enzymes=["BstXI"]) == {"BstXI": [9]}


def test_find_restriction_sites_over_full_enzyme_set():
    """The full enzyme set finds the known cutter and reports the others as non cutting."""
    sites = SequenceService.find_restriction_sites("GAATTC", linear=True)
    assert sites["EcoRI"] == [2]
    assert sites["BamHI"] == []


def test_restriction_cuts_match_biopython():
    """Cutting positions agree with Biopython's restriction search, linear and circular."""
    assert SequenceService.find_restriction_sites("GAATTC", linear=True, enzymes=["EcoRI"])["EcoRI"] == EcoRI.search(Seq("GAATTC"))
    assert SequenceService.find_restriction_sites("GAATTC", linear=False, enzymes=["EcoRI"])["EcoRI"] == EcoRI.search(Seq("GAATTC"), False)
    assert SequenceService.find_restriction_sites("GAATTCGAATTC", linear=True, enzymes=["EcoRI"])["EcoRI"] == EcoRI.search(Seq("GAATTCGAATTC"))


def test_degenerate_restriction_cuts_match_biopython():
    """Degenerate enzyme sites agree with Biopython's ambiguous site handling."""
    assert SequenceService.find_restriction_sites("CCANNNNNNTGG", linear=True, enzymes=["BstXI"])["BstXI"] == BstXI.search(Seq("CCANNNNNNTGG"))


def test_find_restriction_sites_ignores_whitespace():
    """Line breaks from pasted sequences do not affect the restriction map."""
    assert SequenceService.find_restriction_sites("GA\nATTC", linear=True, enzymes=["EcoRI"]) == {"EcoRI": [2]}


def test_digest_bands_linear_single_cut():
    """A linear digest with one cut has the fragments before and after the cut."""
    assert SequenceService.calculate_digest_bands("GAATTC", linear=True, enzymes=["EcoRI"]) == [1, 5]


def test_digest_bands_linear_multiple_cuts():
    """A linear digest with two cuts has the fragments before, between, and after the cuts."""
    assert SequenceService.calculate_digest_bands("GAATTCGAATTC", linear=True, enzymes=["EcoRI"]) == [1, 5, 6]


def test_digest_bands_circular_multiple_cuts():
    """A circular digest wraps from the last cut back to the first, giving two equal bands."""
    assert SequenceService.calculate_digest_bands("GAATTCGAATTC", linear=False, enzymes=["EcoRI"]) == [6, 6]


def test_digest_bands_circular_single_cut_is_full_length():
    """One cut on a circular molecule leaves a single fragment of the full length."""
    assert SequenceService.calculate_digest_bands("GAATTC", linear=False, enzymes=["EcoRI"]) == [6]


def test_digest_bands_undigested_molecule_is_single_fragment():
    """A sequence that no enzyme cuts is a single undigested fragment."""
    assert SequenceService.calculate_digest_bands("ACGT", linear=True, enzymes=["EcoRI"]) == [4]


def test_get_restriction_enzyme_returns_cut_description():
    """The enzyme description carries the recognition site and the cut notation."""
    info = SequenceService.get_restriction_enzyme("EcoRI")
    assert info["name"] == "EcoRI"
    assert info["site"] == "GAATTC"
    assert info["elucidate"] == "G^AATT_C"
    assert "EcoRI" in info["compatible_ends"]


def test_get_restriction_enzyme_for_degenerate_site():
    """The description of a degenerate enzyme carries its ambiguous site."""
    info = SequenceService.get_restriction_enzyme("BstXI")
    assert info["name"] == "BstXI"
    assert info["site"] == "CCANNNNNNTGG"
    assert info["elucidate"] == "CCAN_NNNN^NTGG"


@pytest.mark.parametrize("method", ["find_restriction_sites", "calculate_digest_bands"])
def test_restriction_functions_reject_unsupported_characters(method):
    """Restriction analysis rejects characters outside the IUPAC nucleotide alphabet."""
    with pytest.raises(ValueError):
        getattr(SequenceService, method)("GA1TTC", linear=True, enzymes=["EcoRI"])


def test_find_restriction_sites_rejects_unknown_enzyme():
    """Restriction analysis rejects enzyme names that are not in the known set."""
    with pytest.raises(ValueError):
        SequenceService.find_restriction_sites("GAATTC", linear=True, enzymes=["NotARealEnzyme"])


# ---------------------------------------------------------------------
# Vector oligo map
# ---------------------------------------------------------------------


def test_find_sequencing_primer_features_matches_oligo_on_vector():
    """The sense oligo is placed forward on the vector between its bounds."""
    features = SequenceService.find_sequencing_primer_features(
        "ATGCATGCATGCATGC",
        [{"id": 1, "lims_id": "O123", "sequence": "ATGCATGCATGC", "name": "MyPrimer", "status": "ACTIVE"}],
    )
    assert len(features) == 1
    feature = features[0]
    assert feature.get_feature_type() == "sequencing primer"
    assert feature.get_feature_name() == "O123"
    assert feature.get_feature_start() == 1
    assert feature.get_feature_end() == 12
    assert feature.get_feature_direction() == "forward"
    assert feature.get_feature_descriptor_type() == "atgcatgcatgc"
    assert feature.get_feature_descriptor_name() == SequenceService.calculate_tm("ATGCATGCATGC")


def test_find_sequencing_primer_features_matches_reverse_complement_oligo():
    """The antisense oligo is placed on the reverse strand of the vector."""
    features = SequenceService.find_sequencing_primer_features(
        "AAAAAAAAGGGG",
        [{"id": 2, "lims_id": "O124", "sequence": "TTTTTTTT", "name": "Rev", "status": "ACTIVE"}],
    )
    assert len(features) == 1
    feature = features[0]
    assert feature.get_feature_direction() == "reverse"
    assert feature.get_feature_start() == 8
    assert feature.get_feature_end() == 1


def test_find_sequencing_primer_features_skips_unmatched_and_failed_oligos():
    """Failed oligos and oligos without a vector match are not placed."""
    features = SequenceService.find_sequencing_primer_features(
        "ATGCATGCATGCATGC",
        [
            {"id": 3, "lims_id": "O125", "sequence": "GGGGTTTT", "name": "Unmatched", "status": "Failed"},
            {"id": 4, "lims_id": "O126", "sequence": "TTTTTTTT", "name": "Unmatched", "status": "ACTIVE"},
        ],
    )
    assert features == []


def test_prepare_oligo_map_features_sorts_by_size_descending():
    """The map features are sorted by descending size for drawing."""
    prepared = SequenceService.prepare_oligo_map_features(
        [
            SequenceFeature("sequencing primer", "O1", 30, 38, "forward", "ACGTACGTAC", 40.0),
            SequenceFeature("sequencing primer", "O2", 10, 22, "forward", "ACGTACGTAC", 41.0),
            SequenceFeature("promoter", "lacO1", 5, 9, "forward", "ACGTACGTAC", 42.0),
        ],
    )
    assert [feature.get_feature_name() for feature in prepared] == ["O2", "O1", "lacO1"]


def test_draw_oligo_map_renders_a_page():
    """The vector oligo map draws onto a ReportLab canvas and saves a page."""
    from io import BytesIO

    from reportlab.pdfgen import canvas as reportlab_canvas

    buffer = BytesIO()
    pdf_canvas = reportlab_canvas.Canvas(buffer)
    SequenceService.draw_oligo_map(
        pdf_canvas,
        300,
        [SequenceFeature("sequencing primer", "O123", 10, 18, "forward", "ATGCATGCATGC", 42.0)],
        "V123",
        oligo_names={"O123": "MyPrimer"},
    )
    assert len(buffer.getvalue()) > 0


def test_find_sequencing_primer_map_reports_oligo_block():
    """The primer map content carries the header, the oligo, and the overlaps."""
    content = SequenceService.find_sequencing_primer_map(
        "V123",
        "ATGCATGCATGCATGC",
        [{"id": 1, "lims_id": "O123", "sequence": "ATGCATGCATGC", "name": "MyPrimer", "status": "ACTIVE"}],
        features=[SequenceFeature("promoter", "lacO1", 5, 9, "forward", "ACGTACGTAC", 42.0)],
        cdna_start=5,
        cdna_end=13,
    )
    assert "Sequencing Primers for V123\n\nVector length: 16 nt\n" in content
    assert "cDNA: 5-13\n" in content
    assert "O123 MyPrimer: " in content
    assert "atgcatgcatgc, forward" in content
    assert "Start position = 1\nStop position = 12" in content
    assert "Tm: 36.0ºC" in content
    assert "Overlapping features:\nLaco1 promoter: 5-9\n" in content
    assert content.endswith(
        "\n--------------------------------------------------\n\nNOTE: Only Oligos in OpenFreezer whose protocol is 'sequencing' and whose sequence is an exact match to the vector are reported.\n",
    )


def test_find_sequencing_primer_map_uses_reverse_complement_for_antisense_oligo():
    """The antisense oligo is reported through its reverse complement match."""
    content = SequenceService.find_sequencing_primer_map(
        "V124",
        "AAAAAAAAGGGG",
        [{"id": 2, "lims_id": "O124", "sequence": "TTTTTTTT", "name": "Rev", "status": "ACTIVE"}],
    )
    assert "O124 Rev: " in content
    assert ", reverse" in content
    assert "Start position = 1\nStop position = 8" in content
    assert "Tm: 16.0ºC" in content


def test_find_sequencing_primer_map_skips_unmatched_and_failed_oligos():
    """The map content holds only the header and the legacy note for no match."""
    content = SequenceService.find_sequencing_primer_map(
        "V126",
        "ATGCATGCATGCATGC",
        [
            {"id": 3, "lims_id": "O125", "sequence": "GGGGTTTT", "name": "Unmatched", "status": "Failed"},
            {"id": 4, "lims_id": "O126", "sequence": "TTTTTTTT", "name": "Unmatched", "status": "ACTIVE"},
        ],
    )
    assert content.startswith("\nSequencing Primers for V126\n\nVector length: 16 nt\n")
    assert "Overlapping features" not in content
    assert content.endswith(
        "\n--------------------------------------------------\n\nNOTE: Only Oligos in OpenFreezer whose protocol is 'sequencing' and whose sequence is an exact match to the vector are reported.\n",
    )


def test_find_genbank_content_builds_header_and_origin():
    """The GenBank content carries the vector header and the origin lines."""
    content = SequenceService.find_genbank_content(
        vector_name="V123",
        vector_sequence="ATGCATGCATGCATGC",
        vector_type="plasmid",
        vector_description="My plasmid",
        vector_comments="Some comments",
        vector_source="Addgene",
        accession="AB123456",
        features=[],
    )
    assert "LOCUS       V123      16 bp    DNA   CIRCULAR        " in content
    assert "DEFINITION  plasmid, My plasmid\n" in content
    assert "ACCESSION   AB123456\n" in content
    assert "KEYWORDS    .\n" in content
    assert "SOURCE      .\n" in content
    assert "  ORGANISM  .\n" in content
    assert "REFERENCE   1  (bases 1 to 16)\n" in content
    assert "  AUTHORS   Addgene\n" in content
    assert "  JOURNAL   Unpublished\n" in content
    assert "COMMENT     Some comments\n" in content
    assert "FEATURES             Location/Qualifiers\n" in content
    assert "     source          1..16\n" in content
    assert "\nORIGIN\n" in content
    assert "ATGCATGCAT GCATGC" in content
    assert content.endswith("\n//\n")


def test_find_genbank_content_writes_cdna_insert_feature():
    """The GenBank content writes the cDNA insert feature with its qualifiers."""
    content = SequenceService.find_genbank_content(
        vector_name="V123",
        vector_sequence="ATGCATGCATGCATGC",
        vector_type="plasmid",
        vector_description="My plasmid",
        vector_comments="",
        vector_source="Addgene",
        accession="AB123456",
        features=[
            SequenceFeature("cDNA Insert", "MyInsert", 10, 16, "forward", "", "PEPTIDE"),
        ],
        organism="escherichia coli",
        insert_name="MyInsert",
        alternate_ids=["Alt123"],
        entrez_gene_id="12345",
        protein_sequence="PEPTIDE",
    )
    assert "     CDS" + " " * 13 + "10..16\n" in content
    assert " " * 21 + "/organism=Escherichia Coli\n" in content
    assert " " * 21 + "/gene=MyInsert\n" in content
    assert " " * 21 + "/note=accession: AB123456\n" in content
    assert " " * 21 + "/note=Alt123 \n" in content
    assert " " * 21 + "/db_xref=GeneID:12345\n" in content
    assert " " * 21 + "/translation=PEPTIDE\n" in content
    assert " " * 21 + "/SECDrawas=Gene\n" in content


def test_find_genbank_content_writes_promoter_feature():
    """The GenBank content writes the promoter feature, forward or reverse."""
    forward = SequenceService.find_genbank_content(
        vector_name="V123",
        vector_sequence="ATGCATGCATGCATGC",
        vector_type="plasmid",
        vector_description="My plasmid",
        vector_comments="",
        vector_source="Addgene",
        accession="AB123456",
        features=[SequenceFeature("Promoter", "lacO1", 5, 9, "forward", "", "")],
    )
    assert ("     promoter        " + str(5) + ".." + str(9) + "\n") in forward

    reverse = SequenceService.find_genbank_content(
        vector_name="V123",
        vector_sequence="ATGCATGCATGCATGC",
        vector_type="plasmid",
        vector_description="My plasmid",
        vector_comments="",
        vector_source="Addgene",
        accession="AB123456",
        features=[SequenceFeature("Promoter", "lacO1", 5, 9, "reverse", "", "")],
    )
    assert ("     promoter        complement(" + str(5) + ".." + str(9) + ")\n") in reverse


def test_find_genbank_content_parses_with_biopython():
    """The GenBank export parses back to the same sequence and features, without warnings."""
    import warnings
    from io import StringIO

    from Bio import SeqIO

    sequence = "ATGC" * 40
    content = SequenceService.find_genbank_content(
        vector_name="V123",
        vector_sequence=sequence,
        vector_type="plasmid",
        vector_description="My plasmid",
        vector_comments="",
        vector_source="Addgene",
        accession="AB123456",
        features=[
            SequenceFeature("Promoter", "lacO1", 2, 5, "forward", "", ""),
            SequenceFeature("Intron", "intron1", 20, 40, "reverse", "", ""),
        ],
    )
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        record = SeqIO.read(StringIO(content), "genbank")
    assert str(record.seq) == sequence
    assert [feature.type for feature in record.features] == ["source", "promoter", "intron"]


def test_find_fasta_content_parses_with_biopython():
    """The FASTA export parses back to the same identifier and sequence."""
    from io import StringIO

    from Bio import SeqIO

    content = SequenceService.find_fasta_content("DNA", "V123", "MyInsert", "ATGC ATGC ATGC")
    records = list(SeqIO.parse(StringIO(content), "fasta"))
    assert len(records) == 1
    assert records[0].id == "V123:"
    assert str(records[0].seq) == "ATGCATGCATGC"


def test_find_fasta_content_builds_dna_content():
    """The DNA FASTA content names the sequence length and the sequence body."""
    content = SequenceService.find_fasta_content("DNA", "V123", "MyInsert", "ATGCATGCATGCATGC")
    assert content == ">V123: MyInsert; length 16\nATGCATGCATGCATGC\n"

    spaced = SequenceService.find_fasta_content("DNA", "V124", "MyInsert", "ATGC ATGC ATGC")
    assert spaced == ">V124: MyInsert; length 12\nATGCATGCATGC\n"


def test_find_fasta_content_builds_protein_content():
    """The protein FASTA content names the translation window of the longest ORF."""
    content = SequenceService.find_fasta_content("Protein", "V123", "MyInsert", "MK*", 5, 13)
    assert content == ">V123: MyInsert; length 3 (translation of the longest ORF at nt 5-13)\nMK*\n"


def test_find_fasta_content_builds_rna_content():
    """The RNA FASTA content names the sequence length and the trimmed sequence."""
    content = SequenceService.find_fasta_content("RNA", "V123", "MyInsert", "AUGGCUAUGGCU")
    assert content == ">V123: MyInsert; length 12\nAUGGCUAUGGCU\n"


# ---------------------------------------------------------------------
# Vector sequence assembly and insert translation
# ---------------------------------------------------------------------


def test_linker_from_oligo_returns_empty_linker_for_matching_primer():
    """The linker is empty when the insert sequence starts with the primer."""
    assert SequenceService.linker_from_oligo("GTACAAAAAA", "GTACAAAAAA") == ""


def test_linker_from_oligo_returns_full_primer_when_not_found():
    """The whole primer is the linker when the insert does not start with it."""
    assert SequenceService.linker_from_oligo("AAAACCCC", "GGGGTTTT") == "GGGGTTTT"


def test_linker_from_oligo_accumulates_leading_primer_bases():
    """The linker carries the leading primer bases that precede the insert."""
    assert SequenceService.linker_from_oligo("ATGAAATAA", "TGAAATAA") == "TGAAATA"


def test_construct_recombination_vector_replaces_lop_with_donor_insert():
    """The LoxP site of the parent vector is replaced by the donor insert."""
    parent = "AAAA" + _LOXP + "CCCC"
    donor = "GGGG" + _LOXP + "TTTT" + _LOXP + "GGGG"
    expected = "AAAA" + _LOXP + "tttt" + _LOXP + "CCCC"
    assert SequenceService.construct_recombination_vector(parent, donor) == expected


def test_construct_recombination_vector_rejects_parent_without_lop():
    """A parent vector without a LoxP site cannot be assembled."""
    donor = "GGGG" + _LOXP + "TTTT" + _LOXP + "GGGG"
    with pytest.raises(ValueError):
        SequenceService.construct_recombination_vector("AAAACCCC", donor)


def test_construct_recombination_vector_rejects_parent_with_two_lops():
    """A parent vector holding two LoxP sites cannot be assembled."""
    with pytest.raises(ValueError):
        SequenceService.construct_recombination_vector(
            "AAAA" + _LOXP + _LOXP + "CCCC",
            "GGGG" + _LOXP + "TTTT" + _LOXP + "GGGG",
        )


def test_construct_recombination_vector_rejects_empty_parent():
    """An empty parent vector sequence is refused."""
    with pytest.raises(ValueError):
        SequenceService.construct_recombination_vector("", "GGGG" + _LOXP + "TTTT" + _LOXP + "GGGG")


def test_find_insert_cdna_slices_between_one_based_inclusive_bounds():
    """The cDNA slice starts before the start coordinate and ends at the end one."""
    assert SequenceService.find_insert_cdna("GGGGATGAAATAACCCC", 5, 13) == "ATGAAATAA"
    assert SequenceService.find_insert_cdna("GGGGATGAAATAACCCC", 5, 4) == ""


def test_translate_insert_cdna_translates_sliced_cdna_and_maps_coordinates():
    """The cDNA fragment is translated and the coordinates are mapped into the insert."""
    insert = "GGGGATGAAATAACCCC"
    result = SequenceService.translate_insert_cdna(insert, 5, 13, "closed with atg")
    assert result is not None
    assert result.get_sequence() == "MK*"
    assert result.get_frame() == 1
    assert result.get_seq_start() == 5
    assert result.get_seq_end() == 13
    assert result.get_peptide_mass() == pytest.approx(SequenceService.calculate_peptide_mass("MK*"), abs=0.0005)
    # Biopython cross-check of the translated residue mass, in kilodaltons.
    assert result.get_peptide_mass() == pytest.approx(molecular_weight("MK", "protein") / 1000, abs=0.0005)


def test_translate_insert_cdna_returns_none_when_no_open_reading_frame_resolves():
    """An open translation that meets a stop discards the sequence, as in the legacy code."""
    insert = "GGGGATGAAATAACCCC"
    assert SequenceService.translate_insert_cdna(insert, 5, 13, "open with atg") is None
    assert SequenceService.translate_insert_cdna(insert, 5, 4, "closed with atg") is None


# ---------------------------------------------------------------------
# Reading frame defects
# ---------------------------------------------------------------------


def test_translate_ambiguous_codon_translates_to_x_and_keeps_position():
    """A codon with N keeps its residue position, so later coordinates still match the DNA."""
    result = SequenceService.translate("ATGNNNGCTTAA", 1, "closed with atg")
    assert result is not None
    assert result.get_sequence() == "MXA*"
    assert result.get_seq_start() == 1
    assert result.get_seq_end() == 12
    assert result.get_peptide_mass() == 0.0


def test_find_vector_ors_keeps_orf_with_ambiguous_codon():
    """An ambiguous codon inside an ORF does not drop the ORF from the scan."""
    sequence = "ATG" + "NNN" + "GCT" * 99 + "TAA"
    results = SequenceService.find_vector_ors(sequence, 1)
    assert len(results) == 1
    assert results[0].get_sequence().startswith("MX")
    assert results[0].get_seq_start() == 1
    assert results[0].get_seq_end() == len(sequence)


def test_find_vector_ors_gives_each_repeated_orf_its_own_coordinates():
    """Two identical ORFs report their own start positions, not the first one's."""
    orf = "ATG" + "GCT" * 100 + "TAA"
    results = SequenceService.find_vector_ors(orf + orf, 1)
    assert [(result.get_seq_start(), result.get_seq_end()) for result in results] == [(1, 306), (307, 612)]


def test_find_vector_ors_does_not_report_tail_without_stop_codon():
    """A 3' tail with no stop codon is not an ORF and has no negative start."""
    assert SequenceService.find_vector_ors("ATG" + "GCT" * 100, 1) == []


def test_translate_closed_mode_without_stop_returns_none():
    """A closed translation that runs off the sequence has no resolved end and is discarded."""
    assert SequenceService.translate("ATGGCTGCT", 1, "closed with atg") is None
    assert SequenceService.translate("CGGG", 3, "closed no atg") is None


def test_translate_open_mode_stopping_at_once_is_unresolved():
    """An open translation that stops immediately has both coordinates unresolved."""
    result = SequenceService.translate("ATGTAA", 1, "open with atg")
    assert result is not None
    assert result.get_sequence() == ""
    assert (result.get_seq_start(), result.get_seq_end()) == (-1, -1)


def test_translate_special_mode_repeated_orf_keeps_its_own_coordinates():
    """The special cDNA mode reports the position of the chosen ORF, not the first identical Met."""
    result = SequenceService.translate("ATGTAAGCTATGTAA", 1, "special cdna with utrs")
    assert result is not None
    assert result.get_sequence() == "M*"
    assert result.get_seq_start() == 10
    assert result.get_seq_end() == 15


def test_find_insert_cdna_refuses_start_below_one():
    """A cDNA start of zero with a positive end is refused rather than sliced from the end."""
    with pytest.raises(ValueError):
        SequenceService.find_insert_cdna("GGGGATGAAATAACCCC", 0, 5)


# ---------------------------------------------------------------------
# Open reading frame report and overlap labels
# ---------------------------------------------------------------------


def _report_sequence() -> tuple[str, str]:
    """Return a vector with a forward ORF, a spacer, and the reverse complement ORF."""
    orf = "ATG" + "GCT" * 100 + "TAA"
    return orf + "A" * 10 + SequenceService.reverse_complement(orf).upper(), orf


def test_find_vector_frames_report_lists_forward_and_reverse_orfs():
    """The report has a forward and a reverse frame section with numbered ORFs."""
    sequence, _ = _report_sequence()
    report = SequenceService.find_vector_frames_report("V1", sequence)
    assert report.startswith("\nOpen Reading Frames for V1\n")
    assert "5'3' frame 1\n" in report
    assert "3'5' frame 1\n" in report
    assert "ORF no. 1\n======================\nStart position = 1\nStop position = 306\n" in report
    assert "ORF no. 2\n======================\nStart position = 622\nStop position = 317\n" in report
    assert "Length: 102 aa\n" in report


def test_find_vector_frames_report_lists_overlapping_features_by_label():
    """Overlapping features are listed with their overlap labels and coordinates."""
    sequence, _ = _report_sequence()
    features = [
        SequenceFeature("Promoter", "lacO1", 1, 6, "forward"),
        SequenceFeature("PolyA Tail", "SV40", 20, 30, "forward"),
        SequenceFeature("cDNA", "ins", 1, 306, "forward"),
        SequenceFeature("Promoter", "far", 400, 410, "forward"),
    ]
    report = SequenceService.find_vector_frames_report("V1", sequence, features)
    assert "Overlapping features:\n---------------------\nLaco1 promoter: 1-6\nSv40 polyA: 20-30\ncDNA: 1-306\n" in report
    forward_part, reverse_part = report.split("3'5' frame 1")
    assert "Far promoter" not in forward_part
    assert "Far promoter: 400-410\n" in reverse_part


def test_find_vector_frames_report_writes_legacy_molecular_weight_text():
    """The molecular weight is written with twelve significant digits, as in the legacy report."""
    sequence, _ = _report_sequence()
    report = SequenceService.find_vector_frames_report("V1", sequence)
    assert "Molecular Weight: 7.25719 kDa\n" in report


def test_feature_overlap_label_uses_taxonomy_names():
    """The taxonomy names carry the labels that the legacy comparisons never matched."""
    assert _feature_overlap_label("cDNA", "ins") == "cDNA"
    assert _feature_overlap_label("cDNA Insert", "ins") == "cDNA"
    assert _feature_overlap_label("PolyA Tail", "sv40") == "Sv40 polyA"
    assert _feature_overlap_label("Origin of Replication", "pUC") == "Puc ori."
    assert _feature_overlap_label("Tag", "his") == "His tag"
    assert _feature_overlap_label("Selectable Marker", "amp") == "Amp"


def test_find_genbank_content_writes_cdna_taxonomy_name_as_cds():
    """A cDNA feature stored under the taxonomy name is written as the insert CDS."""
    content = SequenceService.find_genbank_content(
        vector_name="V123",
        vector_sequence="ATGCATGCATGCATGC",
        vector_type="plasmid",
        vector_description="d",
        vector_comments="",
        vector_source="s",
        accession="AB1",
        features=[SequenceFeature("cDNA", "MyInsert", 10, 16, "forward", "", "PEPTIDE")],
        organism="escherichia coli",
        insert_name="MyInsert",
    )
    assert "     CDS             10..16\n" in content
    assert " " * 21 + "/organism=Escherichia Coli\n" in content


# ---------------------------------------------------------------------
# Splice ORFs
# ---------------------------------------------------------------------

_SPLICE_INTRON = "GTCCCCAAAAAAAAAACCTTTTTTTTTTTAG"


def _splice_vector() -> tuple[str, list[SequenceFeature]]:
    """Return a vector whose unspliced frame stops early and whose spliced frame reads through.

    The intron holds a stop codon in frame, so the unspliced sequence has no ORF
    of 100 residues. Removing the intron joins two exons into one ORF of 112
    residues including the stop codon, from nucleotide 1 to 367.
    """
    exon1 = "ATG" + "GCT" * 60
    exon2 = "GCT" * 50 + "TAA"
    sequence = exon1 + _SPLICE_INTRON + exon2
    donor = len(exon1) + 1
    acceptor_end = len(exon1) + len(_SPLICE_INTRON)
    features = [
        SequenceFeature("Miscellaneous", "splice donor", donor, donor + 1, "forward"),
        SequenceFeature("Miscellaneous", "splice acceptor", acceptor_end - 1, acceptor_end, "forward"),
    ]
    return sequence, features


def test_find_splice_pairs_pairs_each_donor_with_its_closest_following_acceptor():
    """Each donor pairs with the nearest acceptor after it, by its end coordinate."""
    features = [
        SequenceFeature("Miscellaneous", "splice donor", 10, 11, "forward"),
        SequenceFeature("Miscellaneous", "splice acceptor", 50, 60, "forward"),
        SequenceFeature("Miscellaneous", "splice acceptor", 80, 90, "forward"),
    ]
    assert SequenceService.find_splice_pairs(features) == [(10, 60)]


def test_find_splice_pairs_does_not_carry_an_acceptor_to_a_later_donor():
    """A donor with no acceptor after it is not paired with the previous donor's acceptor."""
    features = [
        SequenceFeature("Miscellaneous", "splice donor", 10, 11, "forward"),
        SequenceFeature("Miscellaneous", "splice donor", 200, 201, "forward"),
        SequenceFeature("Miscellaneous", "splice acceptor", 50, 60, "forward"),
    ]
    assert SequenceService.find_splice_pairs(features) == [(10, 60)]


def test_find_splice_orfs_joins_exons_across_the_removed_intron():
    """The spliced ORF spans the original vector from nucleotide 1 to 367."""
    sequence, features = _splice_vector()
    forward = [orf for orf in SequenceService.find_splice_orfs(sequence, features) if orf.get_orientation() == "forward"]
    assert len(forward) == 1
    assert forward[0].get_frame() == 1
    assert (forward[0].get_seq_start(), forward[0].get_seq_end()) == (1, 367)
    assert len(forward[0].get_sequence()) == 112


def test_find_splice_orfs_maps_a_start_after_the_splice_point():
    """An ORF that starts in the downstream exon has its start shifted by the removed length."""
    exon1 = "GCC"
    exon2 = "ATG" + "GCT" * 100 + "TAA"
    sequence = exon1 + _SPLICE_INTRON + exon2
    donor = len(exon1) + 1
    acceptor_end = len(exon1) + len(_SPLICE_INTRON)
    features = [
        SequenceFeature("Miscellaneous", "splice donor", donor, donor + 1, "forward"),
        SequenceFeature("Miscellaneous", "splice acceptor", acceptor_end - 1, acceptor_end, "forward"),
    ]
    forward = [orf for orf in SequenceService.find_splice_orfs(sequence, features) if orf.get_orientation() == "forward"]
    assert len(forward) == 1
    assert forward[0].get_seq_start() == 35
    assert sequence[34:37] == "ATG"
    assert forward[0].get_seq_end() == len(sequence)


def test_find_splice_orfs_reverse_uses_the_reverse_frame_rule():
    """On the reverse strand the ORF reports the swapped start and stop of the reverse frame report."""
    sequence, _ = _splice_vector()
    length = len(sequence)
    reverse_sequence = SequenceService.reverse_complement(sequence).upper()
    # The intron lies at 184 to 214 on the forward strand, so on the reverse
    # complement its donor starts at 154 and its acceptor ends at 184.
    reverse_features = [
        SequenceFeature("Miscellaneous", "splice donor", length - 214 + 1, length - 214 + 2, "forward"),
        SequenceFeature("Miscellaneous", "splice acceptor", length - 184, length - 184 + 1, "forward"),
    ]
    reverse = [orf for orf in SequenceService.find_splice_orfs(reverse_sequence, reverse_features) if orf.get_orientation() == "reverse"]
    assert len(reverse) == 1
    assert (reverse[0].get_seq_start(), reverse[0].get_seq_end()) == (367, 1)


def test_find_splice_orf_report_writes_one_heading_and_numbers_from_first_orf():
    """The splice report has a single heading and numbers its ORFs from the given value."""
    sequence, features = _splice_vector()
    report = SequenceService.find_splice_orf_report("V1", sequence, features, first_orf_no=5)
    assert report.startswith("===============================================================\nORFs generated from potential splicing events:\n")
    assert report.count("5'3' frame 1\n") == 1
    assert "ORF no. 5\n======================\nStart position = 1\nStop position = 367\nLength: 112 aa\n" in report


def test_find_splice_orfs_without_splice_features_returns_nothing():
    """A vector without donor and acceptor features has no splicing events."""
    assert SequenceService.find_splice_orfs("ATG" + "GCT" * 120 + "TAA") == []
    assert SequenceService.find_splice_orf_report("V1", "ATG" + "GCT" * 120 + "TAA").count("ORF no.") == 0


# ---------------------------------------------------------------------
# Restriction map output
# ---------------------------------------------------------------------


def test_find_restriction_map_report_writes_one_band_for_one_site():
    """A circular vector with one site has one band equal to its length."""
    assert SequenceService.find_restriction_map_report("V1", "GAATTC", ["EcoRI"]) == "V1: \n[6]\n\n"


def test_find_restriction_map_report_writes_sorted_bands_for_two_enzymes():
    """Two enzymes on a circular vector give two bands, sorted, as the legacy report did."""
    report = SequenceService.find_restriction_map_report("V1", "GAATTCGGATCC", ["EcoRI", "BamHI"])
    assert report == "V1: \n[6, 6]\n\n"


def test_find_restriction_map_report_omits_bands_when_nothing_cuts():
    """A vector cut by none of the enzymes has the header and no band line."""
    assert SequenceService.find_restriction_map_report("V1", "GAATTCGAATTC", ["EcoRV"]) == "V1: \n\n"


def test_calculate_digest_bands_counts_coincident_cut_once():
    """Isoschizomers that cut at one position make one cut, not a zero-length fragment."""
    assert SequenceService.calculate_digest_bands("AAAAGTTAACAAAAGG", linear=False, enzymes=["HpaI", "KspAI"]) == [16]


def test_find_restriction_analysis_text_has_legacy_header_and_enzyme_lines():
    """The full analysis carries the legacy header and lists EcoRI with its cut positions."""
    text = SequenceService.find_restriction_analysis_text("V1", "GAATTCAAAAAAAAGAATTCC")
    assert text.startswith("==============================================\nRestriction analysis for V1\n")
    assert re.search(r"^EcoRI\s+:\s+\d", text, re.MULTILINE)


_ANALYSIS_SEQUENCE = "GAATTCAAAAAAAAGAATTCCAAAGGATCCAAAAAAAAAAAAAA"


def _listed_cut_counts(text: str) -> dict[str, int]:
    """Return the number of cut positions listed for each enzyme in a restriction analysis text."""
    counts = {}
    for name, positions in re.findall(r"^(\w+)\s*:\s*([\d, ]*)\.?$", text, re.MULTILINE):
        counts[name] = len([p for p in positions.replace(".", "").split(",") if p.strip()])
    return counts


def test_find_restriction_analysis_text_default_lists_enzymes_with_any_cut_count():
    """Without max_cuts the analysis lists both single and double cutters, as the legacy routine did."""
    text = SequenceService.find_restriction_analysis_text("V1", _ANALYSIS_SEQUENCE)
    counts = _listed_cut_counts(text)
    assert counts["EcoRI"] == 2
    assert counts["BamHI"] == 1


def test_find_restriction_analysis_text_max_cuts_drops_frequent_cutters():
    """With max_cuts of one, an enzyme that cuts twice is not listed and every listed enzyme cuts once."""
    text = SequenceService.find_restriction_analysis_text("V1", _ANALYSIS_SEQUENCE, max_cuts=1)
    counts = _listed_cut_counts(text)
    assert "EcoRI" not in counts
    assert counts["BamHI"] == 1
    assert all(count == 1 for count in counts.values())


def test_find_restriction_analysis_text_max_cuts_drops_non_cutting_enzymes():
    """A capped analysis lists no enzyme that does not cut the sequence."""
    text = SequenceService.find_restriction_analysis_text("V1", _ANALYSIS_SEQUENCE, max_cuts=5)
    assert "EcoRV" not in _listed_cut_counts(text)
    assert all(count >= 1 for count in _listed_cut_counts(text).values())


def test_find_restriction_analysis_text_rejects_max_cuts_below_one():
    """A cap below one is refused rather than returning an empty listing."""
    with pytest.raises(ValueError):
        SequenceService.find_restriction_analysis_text("V1", _ANALYSIS_SEQUENCE, max_cuts=0)


# ---------------------------------------------------------------------
# Non-recombinant vector construction
# ---------------------------------------------------------------------

_NONRECOMB_PARENT = "AAAAGAATTCCCCCCGGATCCAAAA"
_NONRECOMB_INSERT = "CCGAATTCAAAAAAGGATCCCC"


def test_construct_non_recombinant_vector_replaces_region_between_distinct_sites():
    """The parent between its EcoRI and BamHI sites is replaced by the insert between the same sites."""
    result = SequenceService.construct_non_recombinant_vector(_NONRECOMB_PARENT, _NONRECOMB_INSERT, "EcoRI", "BamHI")
    assert result == "AAAAGAATTCAAAAAAGGATCCAAAA"


def test_construct_non_recombinant_vector_uses_first_and_last_sites_for_identical_enzymes():
    """With one enzyme at both ends, the parent is cut at its first and last sites and the insert between its first and last."""
    parent = "AAAAGAATTCCCCCGAATTCAAAA"
    insert = "CCGAATTCAAAAGAATTCCC"
    result = SequenceService.construct_non_recombinant_vector(parent, insert, "EcoRI", "EcoRI")
    assert result == "AAAAGAATTCAAAAGAATTCAAAA"


def test_construct_non_recombinant_vector_reverse_insert_gives_the_same_sequence():
    """Reverse complementing the insert and asking for reversal gives the same vector, ignoring case."""
    reversed_insert = SequenceService.reverse_complement(_NONRECOMB_INSERT)
    forward = SequenceService.construct_non_recombinant_vector(_NONRECOMB_PARENT, _NONRECOMB_INSERT, "EcoRI", "BamHI")
    result = SequenceService.construct_non_recombinant_vector(
        _NONRECOMB_PARENT, reversed_insert, "EcoRI", "BamHI", reverse_insert=True,
    )
    assert result.upper() == forward


def test_construct_non_recombinant_vector_keeps_insert_region_case():
    """The insert region keeps the case of the insert, and the parent is returned in upper case."""
    result = SequenceService.construct_non_recombinant_vector(_NONRECOMB_PARENT.lower(), _NONRECOMB_INSERT.lower(), "EcoRI", "BamHI")
    assert result == "AAAAG" + "aattcaaaaaag" + "GATCCAAAA"


def test_construct_non_recombinant_vector_refuses_missing_parent_three_prime_site():
    """A parent without its 3' site is refused, where the legacy code returned an empty string."""
    parent = "AAAAGAATTCCCCCCAAAA"
    with pytest.raises(VectorConstructionError):
        SequenceService.construct_non_recombinant_vector(parent, _NONRECOMB_INSERT, "EcoRI", "BamHI")


def test_construct_non_recombinant_vector_refuses_missing_parent_five_prime_site():
    """A parent without its 5' site is refused."""
    parent = "AAAACCCCCCGGATCCAAAA"
    with pytest.raises(VectorConstructionError):
        SequenceService.construct_non_recombinant_vector(parent, _NONRECOMB_INSERT, "EcoRI", "BamHI")


def test_construct_non_recombinant_vector_refuses_five_prime_site_after_three_prime_on_parent():
    """A parent whose 5' site lies after its 3' site is refused."""
    parent = "AAAAGGATCCCCCCGAATTCAAAA"
    with pytest.raises(VectorConstructionError):
        SequenceService.construct_non_recombinant_vector(parent, _NONRECOMB_INSERT, "EcoRI", "BamHI")


def test_construct_non_recombinant_vector_refuses_insert_without_both_sites():
    """An insert lacking the 3' site is refused."""
    insert = "CCGAATTCAAAAAACCCC"
    with pytest.raises(VectorConstructionError):
        SequenceService.construct_non_recombinant_vector(_NONRECOMB_PARENT, insert, "EcoRI", "BamHI")


def test_construct_non_recombinant_vector_refuses_unknown_enzyme_and_empty_inputs():
    """Unknown enzymes, empty sequences, and missing sites are refused."""
    with pytest.raises(VectorConstructionError):
        SequenceService.construct_non_recombinant_vector(_NONRECOMB_PARENT, _NONRECOMB_INSERT, "NotAnEnzyme", "BamHI")
    with pytest.raises(VectorConstructionError):
        SequenceService.construct_non_recombinant_vector("", _NONRECOMB_INSERT, "EcoRI", "BamHI")
    with pytest.raises(VectorConstructionError):
        SequenceService.construct_non_recombinant_vector(_NONRECOMB_PARENT, "", "EcoRI", "BamHI")
    with pytest.raises(VectorConstructionError):
        SequenceService.construct_non_recombinant_vector(_NONRECOMB_PARENT, _NONRECOMB_INSERT, "EcoRI", None)


_DEGENERATE_PARENT = "AAAA" + "ACCAGGT" + "CCCC" + "ACCAGGT" + "AAAA"


def test_construct_non_recombinant_vector_accepts_degenerate_sites_with_matching_overhangs():
    """A degenerate site whose cut bases match on both molecules is assembled, as the legacy overhang check allows."""
    insert = "GG" + "ACCAGGT" + "TTTT" + "ACCAGGT" + "GG"
    result = SequenceService.construct_non_recombinant_vector(_DEGENERATE_PARENT, insert, "MabI", "MabI")
    assert result == "AAAAACCAGGTTTTTACCAGGTAAAA"


def test_construct_non_recombinant_vector_refuses_degenerate_sites_with_different_overhangs():
    """Two sites that match the degenerate pattern but carry different overhang bases are refused."""
    insert = "GG" + "ACCAGGT" + "TTTT" + "ACCTGGT" + "GG"
    with pytest.raises(VectorConstructionError, match="3' overhangs"):
        SequenceService.construct_non_recombinant_vector(_DEGENERATE_PARENT, insert, "MabI", "MabI")


# ---------------------------------------------------------------------
# Hybrid cloning sites
# ---------------------------------------------------------------------

_HYBRID_PARENT = "AAAA" + "GTCGAC" + "CCCC" + "CTCGAG" + "AAAA"


def test_hybrid_junction_joins_compatible_enzymes_by_their_flanks_and_overhang():
    """The SalI and XhoI junction is G, the shared TCGA overhang, then G."""
    assert SequenceService._hybrid_junction("SalI", "XhoI") == "GTCGAG"


def test_hybrid_junction_of_an_enzyme_with_itself_is_its_site():
    """Joining an enzyme to itself reproduces its site, including a 3' overhang enzyme."""
    assert SequenceService._hybrid_junction("EcoRI", "EcoRI") == "GAATTC"
    assert SequenceService._hybrid_junction("PstI", "PstI") == "CTGCAG"


def test_hybrid_junction_refuses_enzymes_with_different_overhangs():
    """EcoRI (AATT) and SalI (TCGA) cannot be hybridized."""
    with pytest.raises(VectorConstructionError):
        SequenceService._hybrid_junction("EcoRI", "SalI")


def test_construct_hybrid_vector_five_prime_hybrid_with_plain_three_prime_site():
    """The vector's 5' site is replaced by the junction, and the 3' site is kept."""
    result = SequenceService.construct_hybrid_vector(_HYBRID_PARENT, "TTTT", ("SalI", "XhoI"), "XhoI")
    assert result == "AAAAGTCGAGttttCTCGAGAAAA"


def test_construct_hybrid_vector_places_linkers_at_the_junctions():
    """Linkers sit between each junction and the insert."""
    result = SequenceService.construct_hybrid_vector(_HYBRID_PARENT, "TTTT", ("SalI", "XhoI"), "XhoI", "GG", "CC")
    assert result == "AAAAGTCGAGGGttttCCCTCGAGAAAA"


def test_construct_hybrid_vector_both_ends_hybrid_replaces_both_vector_sites_once():
    """With hybrid sites at both ends, each vector site is replaced once, not copied."""
    result = SequenceService.construct_hybrid_vector(_HYBRID_PARENT, "TTTT", ("SalI", "XhoI"), ("SalI", "XhoI"))
    assert result == "AAAAGTCGAGttttGTCGAGAAAA"


def test_construct_hybrid_vector_three_prime_hybrid_with_plain_five_prime_site():
    """The 3' site is replaced by its junction, and the plain 5' site is kept."""
    parent = "AAAA" + "GAATTC" + "CCCC" + "CTCGAG" + "AAAA"
    result = SequenceService.construct_hybrid_vector(parent, "TTTT", "EcoRI", ("SalI", "XhoI"))
    assert result == "AAAAGAATTCttttGTCGAGAAAA"


def test_construct_hybrid_vector_accepts_a_site_at_position_zero():
    """A 5' site at the first base is valid, where the legacy check rejected position zero."""
    parent = "GTCGAC" + "CCCCCC" + "CTCGAG" + "AAAA"
    result = SequenceService.construct_hybrid_vector(parent, "TTTT", ("SalI", "XhoI"), "XhoI")
    assert result == "GTCGAGttttCTCGAGAAAA"


def test_construct_hybrid_vector_requires_a_hybrid_site():
    """Two plain sites are not a hybrid construction and are refused."""
    with pytest.raises(VectorConstructionError):
        SequenceService.construct_hybrid_vector(_HYBRID_PARENT, "TTTT", "SalI", "XhoI")


def test_construct_hybrid_vector_refuses_missing_and_misordered_sites():
    """A site missing from the parent, or a 5' site after the 3' site, is refused."""
    with pytest.raises(VectorConstructionError):
        SequenceService.construct_hybrid_vector("AAAACCCCCCCTCGAGAAAA", "TTTT", ("SalI", "XhoI"), "XhoI")
    with pytest.raises(VectorConstructionError):
        SequenceService.construct_hybrid_vector("AAAACTCGAGCCCCCCGTCGACAAAA", "TTTT", ("SalI", "XhoI"), "XhoI")


_DEGENERATE_HYBRID_PARENT = "AAAA" + "ACCAGGT" + "CCCC" + "CTCGAG" + "AAAA"


def test_construct_hybrid_vector_degenerate_junction_uses_the_bases_at_the_cut():
    """A degenerate 5' hybrid takes its overhang from the insert, which must match the vector's bases."""
    insert = "GG" + "ACCAGGT" + "TTT"
    result = SequenceService.construct_hybrid_vector(_DEGENERATE_HYBRID_PARENT, insert, ("MabI", "MabI"), "XhoI")
    assert result == "AAAAACCAGGTggaccaggttttCTCGAGAAAA"


def test_construct_hybrid_vector_refuses_degenerate_junction_with_different_bases():
    """A degenerate pair whose bases differ at the cut is refused, even though both match the pattern."""
    insert = "GG" + "ACCTGGT" + "TTT"
    with pytest.raises(VectorConstructionError, match="overhangs"):
        SequenceService.construct_hybrid_vector(_DEGENERATE_HYBRID_PARENT, insert, ("MabI", "MabI"), "XhoI")


def test_site_start_finds_the_start_of_a_degenerate_site_from_its_cut():
    """The site start is found from the cut position, so a degenerate site is located correctly."""
    enzyme = _cloning_enzyme("MabI")
    assert SequenceService._site_start(enzyme, "AAAACCAGGTAA") == 3
    assert SequenceService._site_start(_cloning_enzyme("EcoRI"), "AAGAATTCAA") == 2
    assert SequenceService._site_start(_cloning_enzyme("PstI"), "AACTGCAGAA") == 2


# ---------------------------------------------------------------------
# Gateway entry and expression clones
# ---------------------------------------------------------------------

_GW_ATTP1 = "CCAACTTT" + "GTACAAAAAA"
_GW_ATTP2 = "TTCAGCTTT" + "CTTGTAC" + "AAAGTTGGCATTATAA"
_GW_PARENT = "AAAA" + _GW_ATTP1 + "CCCC" + _GW_ATTP2 + "AAAA"
_GW_INSERT = "CC" + "gtacaaaaaa" + "GGG" + "tacccaac" + "TTTCTTGTAC" + "TT"
_GW_DESTINATION = "AAAA" + "TTTGTACAAAAAA" + "CCCC" + "TTTCTTGTAC" + "AAAA"
_GW_CLONE = "CC" + "GTACAAAAAA" + "GG" + "TTTCTTGTAC" + "AA"


def test_construct_entry_vector_replaces_the_attp_region_with_the_trimmed_insert():
    """The insert is trimmed to its attB boundaries and placed between the attP1 and attP2 cores."""
    result = SequenceService.construct_entry_vector(_GW_PARENT, _GW_INSERT)
    assert result == "AAAACCAACTTTgtacaaaaaaGGGtacccaacTTTCTTGTACAAAGTTGGCATTATAAAAAA"


def test_construct_entry_vector_accepts_attp1_at_position_zero():
    """An attP1 site at the first base is valid, where the legacy truth test refused it."""
    parent = _GW_ATTP1 + "CCCC" + _GW_ATTP2 + "AAAA"
    result = SequenceService.construct_entry_vector(parent, _GW_INSERT)
    assert result.startswith("CCAACTTTgtacaaaaaa")


def test_construct_expression_vector_replaces_the_attr_region_with_the_clone_region():
    """The entry clone region between its attL boundaries replaces the attR region of the destination."""
    result = SequenceService.construct_expression_vector(_GW_DESTINATION, _GW_CLONE)
    assert result == "AAAATTTgtacaaaaaaggtttcttgtacAAAA"


def test_construct_expression_vector_accepts_a_real_entry_clone():
    """An entry clone built by construct_entry_vector carries its boundaries into the expression clone."""
    entry = SequenceService.construct_entry_vector(_GW_PARENT, _GW_INSERT)
    result = SequenceService.construct_expression_vector(_GW_DESTINATION, entry)
    assert result == "AAAATTTgtacaaaaaagggtacccaactttcttgtacAAAA"


def test_construct_entry_vector_refuses_missing_and_repeated_sites():
    """A missing or repeated attP site is refused."""
    with pytest.raises(VectorConstructionError, match="attP1"):
        SequenceService.construct_entry_vector("AAAA" + _GW_ATTP2 + "AAAA", _GW_INSERT)
    with pytest.raises(VectorConstructionError, match="more than once"):
        SequenceService.construct_entry_vector(_GW_PARENT + _GW_ATTP1, _GW_INSERT)


def test_construct_entry_vector_refuses_insert_without_attb_boundaries():
    """An insert lacking an attB boundary is refused, where the legacy slice gave a wrong insert."""
    with pytest.raises(VectorConstructionError, match="attB"):
        SequenceService.construct_entry_vector(_GW_PARENT, "CCCCCCCC")


def test_construct_entry_vector_refuses_attp1_after_attp2():
    """A parent with its attP2 site before its attP1 site is refused."""
    parent = "AAAA" + _GW_ATTP2 + "CCCC" + _GW_ATTP1 + "AAAA"
    with pytest.raises(VectorConstructionError):
        SequenceService.construct_entry_vector(parent, _GW_INSERT)


def test_construct_expression_vector_refuses_missing_attr_and_missing_clone_boundaries():
    """A missing attR site or a clone without its attL boundaries is refused."""
    with pytest.raises(VectorConstructionError, match="attR1"):
        SequenceService.construct_expression_vector("AAAACCCCAAAA", _GW_CLONE)
    with pytest.raises(VectorConstructionError, match="attL"):
        SequenceService.construct_expression_vector(_GW_DESTINATION, "CCCCCCCC")


def test_construct_expression_vector_refuses_attr1_after_attr2():
    """A destination with its attR2 site before its attR1 site is refused, rather than returning an empty string."""
    destination = "AAAA" + "TTTCTTGTAC" + "CCCC" + "TTTGTACAAAAAA" + "AAAA"
    with pytest.raises(VectorConstructionError):
        SequenceService.construct_expression_vector(destination, _GW_CLONE)


def test_hybrid_junction_refuses_degenerate_enzymes_and_names_the_sequence_based_function():
    """The pattern junction refuses degenerate enzymes, because their pattern does not fix the overhang."""
    with pytest.raises(VectorConstructionError, match="_junction_from_molecules"):
        SequenceService._hybrid_junction("MabI", "MabI")


# ---------------------------------------------------------------------
# Vector map drawing geometry
# ---------------------------------------------------------------------


def test_vector_map_arc_full_circle_closes_the_map():
    """A feature spanning the whole vector covers the full 360 degrees, from the top."""
    assert SequenceService.vector_map_arc(1, 1000, 1000) == (90.0, -360.0)


def test_vector_map_arc_first_base_occupies_the_first_unit():
    """Base 1 starts at the top and spans one unit, so it is inside its own arc."""
    start, extent = SequenceService.vector_map_arc(1, 1, 1000)
    assert start == 90.0
    assert extent == pytest.approx(-0.36)


def test_vector_map_arc_half_circle():
    """Bases 1 to 500 of a 1000 base vector cover the first half of the circle."""
    assert SequenceService.vector_map_arc(1, 500, 1000) == (90.0, -180.0)


def test_vector_map_arc_last_bases_start_where_the_sequence_reaches_them():
    """Bases 901 to 1000 (100 bases) start where base 901 begins, and cover 36 degrees."""
    start, extent = SequenceService.vector_map_arc(901, 1000, 1000)
    assert start == pytest.approx(90.0 - 900 * 0.36)
    assert extent == pytest.approx(-36.0)


def test_vector_map_arc_refuses_invalid_spans_and_lengths():
    """Reversed coordinates, coordinates outside the sequence, and a zero length are refused."""
    with pytest.raises(ValueError):
        SequenceService.vector_map_arc(500, 100, 1000)
    with pytest.raises(ValueError):
        SequenceService.vector_map_arc(1, 1001, 1000)
    with pytest.raises(ValueError):
        SequenceService.vector_map_arc(1, 1, 0)


def test_vector_map_label_point_sits_five_units_outside_the_circle():
    """A label at the top is at (500, 675), and one at the right is at (705, 470)."""
    assert SequenceService.vector_map_label_point(90) == pytest.approx((500.0, 675.0))
    assert SequenceService.vector_map_label_point(0) == pytest.approx((705.0, 470.0))


def test_draw_vector_map_renders_arcs_and_refuses_missing_colours():
    """The map base and a coloured arc render to a page, and an uncoloured feature type is refused."""
    from io import BytesIO

    from reportlab.lib.colors import red
    from reportlab.pdfgen import canvas as reportlab_canvas

    buffer = BytesIO()
    pdf_canvas = reportlab_canvas.Canvas(buffer)
    SequenceService.draw_vector_map_base(pdf_canvas, 1000)
    SequenceService.draw_vector_map_arcs(
        pdf_canvas, 1000, [SequenceFeature("Promoter", "lacO1", 1, 500, "forward")], {"Promoter": red},
    )
    pdf_canvas.showPage()
    pdf_canvas.save()
    assert len(buffer.getvalue()) > 0

    with pytest.raises(ValueError, match="No colour"):
        SequenceService.draw_vector_map_arcs(
            reportlab_canvas.Canvas(BytesIO()), 1000, [SequenceFeature("Tag", "his", 1, 10, "forward")], {"Promoter": red},
        )


# ---------------------------------------------------------------------
# Vector map labels and legend
# ---------------------------------------------------------------------

_LABEL_COLOURS = {
    "Promoter": "red",
    "Tag": "blue",
    "cDNA": "green",
    "5' Cloning Site": "black",
    "3' Cloning Site": "black",
    "5' Linker": "black",
    "3' Linker": "black",
}


def test_vector_map_feature_text_names_cdna_inserts_and_promoters():
    """A cDNA insert is labelled "cDNA Insert" and a promoter carries the word "promoter"."""
    assert SequenceService.vector_map_feature_text(SequenceFeature("cDNA", "ins", 1, 300, "forward")) == "cDNA Insert"
    assert SequenceService.vector_map_feature_text(SequenceFeature("Promoter", "lacO1", 1, 300, "forward")) == "lacO1 promoter"


def test_vector_map_leader_for_a_feature_at_the_top_starts_right_and_goes_up():
    """A feature starting at base 1 has its anchor at the top and its leader to the upper right."""
    placement = SequenceService.vector_map_leader(SequenceFeature("Promoter", "p", 1, 300, "forward"), 1000)
    assert placement["anchor"] == pytest.approx((500.0, 675.0))
    dx = 50 * math.sin(math.radians(45))
    dy = 55 * math.cos(math.radians(45))
    assert placement["elbow"] == pytest.approx((500.0 + dx, 675.0 + dy))
    assert placement["align"] == "left"


def test_vector_map_leader_for_a_feature_in_the_second_half_goes_left_and_down():
    """A feature starting in the second half is labelled to the left, right aligned, below the centre."""
    feature = SequenceFeature("Promoter", "p", 700, 1000, "forward")
    placement = SequenceService.vector_map_leader(feature, 1000)
    start_angle, _ = SequenceService.vector_map_arc(700, 1000, 1000)
    anchor = SequenceService.vector_map_label_point(start_angle)
    assert placement["anchor"] == pytest.approx(anchor)
    assert placement["elbow"][0] < placement["anchor"][0]
    assert placement["elbow"][1] < placement["anchor"][1]
    assert placement["align"] == "right"


def test_plan_vector_map_labels_splits_long_and_short_features_largest_first():
    """Features longer than 150 nt are labelled on the map; shorter ones are listed, largest first."""
    features = [
        SequenceFeature("Tag", "his", 10, 40, "forward"),
        SequenceFeature("Promoter", "lacO1", 1, 300, "forward"),
        SequenceFeature("cDNA", "ins", 400, 900, "forward"),
    ]
    colours = {"Promoter": "red", "Tag": "blue", "cDNA": "green"}
    labels, entries = SequenceService.plan_vector_map_labels(1000, features, colours)
    assert [label["text"] for label in labels] == ["cDNA Insert (400-900)", "lacO1 promoter (1-300)"]
    assert [entry["text"] for entry in entries] == ["his (10-40)"]


def test_plan_vector_map_labels_refuses_a_feature_type_with_no_colour():
    """A feature whose type has no colour is refused, rather than drawn in a default colour."""
    with pytest.raises(ValueError, match="No colour"):
        SequenceService.plan_vector_map_labels(1000, [SequenceFeature("Tag", "his", 10, 40, "forward")], {"Promoter": "red"})


def test_vector_map_legend_layout_follows_the_legacy_formulas():
    """With twelve names the box starts at 853 and is 159 high; with none the spacing is the minimum."""
    layout = SequenceService.vector_map_legend_layout(12)
    assert layout["origin"] == pytest.approx(853.0)
    assert layout["spacing"] == pytest.approx(12.0)
    assert layout["height"] == pytest.approx(159.0)
    assert SequenceService.vector_map_legend_layout(0)["spacing"] == pytest.approx(12.0)


def test_draw_vector_map_labels_and_legend_render_a_page():
    """The labels and the legend render onto a page."""
    from io import BytesIO

    from reportlab.lib.colors import black, blue, green, red
    from reportlab.pdfgen import canvas as reportlab_canvas

    colours = {"Promoter": red, "Tag": blue, "cDNA": green, "5' Cloning Site": black, "3' Cloning Site": black, "5' Linker": black, "3' Linker": black}
    features = [
        SequenceFeature("Promoter", "lacO1", 1, 300, "forward"),
        SequenceFeature("Tag", "his", 10, 40, "forward"),
    ]
    buffer = BytesIO()
    pdf_canvas = reportlab_canvas.Canvas(buffer)
    SequenceService.draw_vector_map_base(pdf_canvas, 1000)
    SequenceService.draw_vector_map_labels(pdf_canvas, 1000, features, colours)
    SequenceService.draw_vector_map_legend(pdf_canvas, ["Promoter", "Tag", "cDNA"], colours)
    pdf_canvas.showPage()
    pdf_canvas.save()
    assert len(buffer.getvalue()) > 0


def test_draw_vector_map_legend_requires_cloning_site_and_linker_colours():
    """The legend always shows the cloning sites and linkers, so each needs a colour."""
    from io import BytesIO

    from reportlab.pdfgen import canvas as reportlab_canvas

    with pytest.raises(ValueError, match="5' Linker"):
        SequenceService.draw_vector_map_legend(
            reportlab_canvas.Canvas(BytesIO()), ["Promoter"], {"Promoter": "red", "5' Cloning Site": "black", "3' Cloning Site": "black", "3' Linker": "black"},
        )


# ---------------------------------------------------------------------
# RNA molecular weight
# ---------------------------------------------------------------------


@pytest.mark.parametrize("sequence", ["A", "AAAA", "ACGU", "GGGCCC", "GCUAGCUAAGGCCUUAUGC"])
def test_calculate_mw_rna_matches_biopython_exactly(sequence):
    """The RNA weight is Biopython's linear RNA weight, rounded to two decimals."""
    assert SequenceService.calculate_mw_rna(sequence) == round(molecular_weight(sequence, "RNA", circular=False), 2)


def test_calculate_mw_rna_uses_a_5_prime_phosphate_and_3_prime_hydroxyl():
    """A single nucleoside monophosphate weighs as AMP does, 347.22 Da, not as the DNA residue would."""
    assert SequenceService.calculate_mw_rna("A") == pytest.approx(347.22, abs=0.005)


def test_calculate_mw_rna_accepts_lower_case_and_whitespace_and_returns_zero_when_empty():
    """Case and whitespace do not change the weight, and an empty sequence gives zero."""
    assert SequenceService.calculate_mw_rna("acg u") == SequenceService.calculate_mw_rna("ACGU")
    assert SequenceService.calculate_mw_rna("") == 0


@pytest.mark.parametrize("sequence", ["ACGT", "ACGN", "ACGX"])
def test_calculate_mw_rna_refuses_dna_and_ambiguous_characters(sequence):
    """A sequence with T, N, or another character is refused, so DNA is not weighed as RNA."""
    with pytest.raises(ValueError, match="RNA"):
        SequenceService.calculate_mw_rna(sequence)


def test_calculate_mw_dna_points_a_uracil_to_the_rna_routine():
    """A U in a DNA sequence is refused, and the message names the RNA routine."""
    with pytest.raises(ValueError, match="calculate_mw_rna"):
        SequenceService.calculate_mw("ACGU")


# ---------------------------------------------------------------------
# RNA composition and mRNA ORF checks (added, not legacy)
# ---------------------------------------------------------------------


def test_rna_gc_and_uridine_content_count_their_bases():
    """GC and uridine content are percentages of the RNA bases, with U not counted as C."""
    assert SequenceService.calculate_gc_rna("GGCCAUUU") == 50.0
    assert SequenceService.calculate_uridine_content_rna("GGCCAUUU") == 37.5
    assert SequenceService.calculate_gc_rna("") == 0
    assert SequenceService.calculate_uridine_content_rna("") == 0


def test_rna_reverse_complement_pairs_a_with_u():
    """The reverse complement of AUGC is GCAU: complement each base, then reverse."""
    assert SequenceService.reverse_complement_rna("AUGC") == "GCAU"
    assert SequenceService.reverse_complement_rna("aaaguu") == "AACUUU"


def test_rna_helpers_refuse_dna_characters():
    """A T in an RNA sequence is refused by every RNA helper."""
    with pytest.raises(ValueError):
        SequenceService.calculate_gc_rna("ACGT")
    with pytest.raises(ValueError):
        SequenceService.reverse_complement_rna("ACGT")


def test_check_mrna_orf_accepts_a_complete_orf_inside_a_transcript():
    """A transcript with a 5' UTR, an ATG-to-stop ORF, and a 3' UTR passes the ORF checks."""
    utr5 = "GGGAAA"
    orf = "AUG" + "GCU" * 4 + "UAA"
    utr3 = "CCCGGG"
    transcript = utr5 + orf + utr3
    result = SequenceService.check_mrna_orf(transcript, len(utr5) + 1, len(utr5) + len(orf))
    assert result == {
        "length": 18,
        "in_frame": True,
        "starts_with_aug": True,
        "ends_with_stop": True,
        "internal_stops": 0,
        "valid": True,
    }


def test_check_mrna_orf_reports_internal_stops_and_a_missing_stop():
    """An internal stop codon and a missing stop are reported as failed checks."""
    internal = SequenceService.check_mrna_orf("AUGUAAGCUUAA", 1, 12)
    assert internal["internal_stops"] == 1
    assert internal["valid"] is False
    no_stop = SequenceService.check_mrna_orf("AUGGCUGCU", 1, 9)
    assert no_stop["ends_with_stop"] is False
    assert no_stop["valid"] is False


def test_check_mrna_orf_flags_a_length_that_is_not_a_multiple_of_three():
    """An ORF that is not a whole number of codons is flagged as out of frame."""
    result = SequenceService.check_mrna_orf("AUGGCUUAAA", 1, 10)
    assert result["in_frame"] is False
    assert result["valid"] is False


def test_check_mrna_orf_refuses_bad_coordinates():
    """Coordinates outside the sequence are refused."""
    with pytest.raises(ValueError):
        SequenceService.check_mrna_orf("AUGUAA", 1, 9)


# ---------------------------------------------------------------------
# RNA with modified residues, poly(A) tail, and cap (added, not legacy)
# ---------------------------------------------------------------------


def test_modified_rna_weight_of_canonical_bases_matches_calculate_mw_rna():
    """With no modification, no tail, and no cap, the weight is the canonical RNA weight."""
    assert SequenceService.calculate_mw_rna_modified(list("ACGU")) == SequenceService.calculate_mw_rna("ACGU")


def test_pseudouridine_weighs_the_same_as_uridine():
    """Pseudouridine is an isomer of uridine, so the two weigh the same."""
    assert SequenceService.calculate_mw_rna_modified(["PSI", "PSI"]) == SequenceService.calculate_mw_rna_modified(["U", "U"])


def test_n1_methylpseudouridine_adds_one_methyl_per_residue():
    """Each N1-methylpseudouridine adds a CH2, 14.02 Da, to a uridine."""
    difference = SequenceService.calculate_mw_rna_modified(["M1PSI", "M1PSI"]) - SequenceService.calculate_mw_rna_modified(["U", "U"])
    assert difference == pytest.approx(2 * 14.01565, abs=0.01)


def test_5_methylcytidine_adds_one_methyl_to_a_cytidine():
    """5-methylcytidine adds a CH2 to a cytidine."""
    difference = SequenceService.calculate_mw_rna_modified(["M5C"]) - SequenceService.calculate_mw_rna_modified(["C"])
    assert difference == pytest.approx(14.01565, abs=0.01)


def test_poly_a_tail_adds_adenosine_residues_at_the_3_prime_end():
    """A tail of ten A residues weighs the same as ten explicit A residues."""
    assert SequenceService.calculate_mw_rna_modified(["G"], polya_length=10) == SequenceService.calculate_mw_rna_modified(["G"] + ["A"] * 10)


def test_cap_mass_is_added_once_as_supplied():
    """The cap mass the caller supplies is added to the weight, and nothing else is derived from it."""
    base = SequenceService.calculate_mw_rna_modified(["A", "C"])
    assert SequenceService.calculate_mw_rna_modified(["A", "C"], cap_mass=150.0) == pytest.approx(base + 150.0)


def test_modified_rna_refuses_unknown_tokens_and_negative_tails():
    """An unknown residue token or a negative tail length is refused."""
    with pytest.raises(ValueError, match="Unknown"):
        SequenceService.calculate_mw_rna_modified(["PSIX"])
    with pytest.raises(ValueError):
        SequenceService.calculate_mw_rna_modified(["A"], polya_length=-1)


def test_modified_rna_with_no_residues_and_no_tail_is_zero():
    """With nothing to weigh, the result is zero, as for the canonical routine."""
    assert SequenceService.calculate_mw_rna_modified([]) == 0


# ---------------------------------------------------------------------
# Template linearisation (added, not legacy)
# ---------------------------------------------------------------------


def _linearisation_template() -> str:
    """Return a circular template with an ORF, an EcoRI site after it, an EcoRV site inside it, and two BamHI sites."""
    orf = "ATGGATATCTAA"
    return "CCCC" + orf + "AAAA" + "GAATTC" + "AAAA" + "GGATCC" + "AAAA" + "GGATCC" + "AAAA"


def test_find_linearisation_sites_keeps_a_unique_cutter_after_the_orf():
    """EcoRI cuts once, after the ORF, at position 22, six bases past the ORF end at 16 counted around the circle."""
    candidates = SequenceService.find_linearisation_sites(_linearisation_template(), 5, 16)
    eco = [candidate for candidate in candidates if candidate["enzyme"] == "EcoRI"]
    assert eco == [{"enzyme": "EcoRI", "cut": 22, "distance": 5}]


def test_find_linearisation_sites_excludes_cuts_inside_the_orf_and_repeated_cutters():
    """EcoRV cuts inside the ORF and BamHI cuts twice, so neither is a candidate."""
    names = [candidate["enzyme"] for candidate in SequenceService.find_linearisation_sites(_linearisation_template(), 5, 16)]
    assert "EcoRV" not in names
    assert "BamHI" not in names


def test_find_linearisation_sites_lists_nearest_first():
    """The candidates are sorted by distance from the ORF end, nearest first."""
    distances = [candidate["distance"] for candidate in SequenceService.find_linearisation_sites(_linearisation_template(), 5, 16)]
    assert distances == sorted(distances)


def test_find_linearisation_sites_refuses_coordinates_outside_the_template():
    """ORF coordinates outside the template are refused."""
    with pytest.raises(ValueError):
        SequenceService.find_linearisation_sites("AAAA", 1, 9)
