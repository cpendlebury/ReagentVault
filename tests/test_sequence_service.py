"""Tests for the ReagentVault sequence service."""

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
