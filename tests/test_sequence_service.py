"""Tests for the ReagentVault sequence service."""

import pytest

from app.services.sequence_service import SequenceService


def test_reverse_complement():
    """The reverse complement is computed via Biopython and lower cased."""
    assert SequenceService.reverse_complement("ATGC") == "gcat"
    assert SequenceService.reverse_complement("ATGCAT") == "atgcat"
    assert SequenceService.reverse_complement("") == ""


def test_calculate_mw():
    """The molecular weight is the weighted base sum minus the correction."""
    assert SequenceService.calculate_mw("ATGC") == 1173.83
    assert SequenceService.calculate_mw("ATGCATGCAT") == 3027.04
    assert SequenceService.calculate_mw("") == -1


def test_calculate_tm():
    """The melting temperature uses the pooled short form below 14 bases."""
    assert SequenceService.calculate_tm("ATGC") == 12
    assert SequenceService.calculate_tm("ATGCATGCAT") == 28
    assert SequenceService.calculate_tm("") == -1


def test_calculate_gc():
    """The GC content is reported as a percentage rounded to two decimals."""
    assert SequenceService.calculate_gc("ATGCATGC") == 50.0
    assert SequenceService.calculate_gc("") == 0


def test_squeeze_filters_to_nucleotides():
    """Only nucleotide characters survive squeezing."""
    assert SequenceService.squeeze("ATGC N") == "ATGCN"
    assert SequenceService.squeeze("atgn") == "atgn"


def test_calculate_peptide_mass():
    """The peptide mass is the residue mass sum plus water, in kilodaltons."""
    assert SequenceService.calculate_peptide_mass("MKT*") == pytest.approx(0.37847)
    assert SequenceService.calculate_peptide_mass("") == 0.0
    assert SequenceService.calculate_peptide_mass("MXT") == 0.0


def test_translate_all_returns_longest_orf():
    """The longest ORF across frames wins for a closed translation."""
    result = SequenceService.translate_all("ATGAAATAA", "closed with atg")
    assert result is not None
    assert result.get_sequence() == "MK*"
    assert result.get_seq_start() == 1
    assert result.get_seq_end() == 9
    assert result.frame == 1
