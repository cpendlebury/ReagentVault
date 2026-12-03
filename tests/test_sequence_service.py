"""Tests for the ReagentVault sequence service.

Two kinds of test live here. Regression tests pin values produced by the
legacy formulas, so a change to the arithmetic is caught. Cross-check tests
compare against Biopython, an independent implementation, so a wrong
convention or a transcription error is caught even if the regression values
were also wrong.
"""

import random

import pytest
from Bio.Seq import Seq
from Bio.SeqUtils import MeltingTemp, molecular_weight

from app.services.sequence_service import _TRIPHLET_TABLE as _CODON_TABLE
from app.services.sequence_service import SequenceService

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
