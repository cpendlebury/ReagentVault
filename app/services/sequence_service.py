# ReagentVault sequence service.
#
# Role: computes the sequence properties that OpenFreezer calculated over DNA
# reagents and vectors: nucleotide validation, GC content, molecular weight,
# melting temperature (legacy approximation and nearest-neighbour), reverse
# complement, translation, peptide mass, sequence features, restriction
# analysis and map output, vector reading frames and splice ORFs, vector
# assembly (LoxP, non-recombinant, hybrid, and Gateway clones), insert
# translation, primer and oligo mapping, the vector oligo map content and
# drawing kernel, and the GenBank and FASTA export content.
#
# Direction of control: the service exposes pure functions over sequence
# strings and explicit inputs. No database state is consulted. The
# database-backed SequenceStoreService calls it for stored sequences, and the
# database layer that supplies cloning sites, linkers, and oligos will call it
# as those are stored.
#
# Conventions (these are part of the contract, not incidental):
#   - Molecular weight assumes a linear single stranded oligonucleotide with a
#     5' hydroxyl and 3' hydroxyl. Biopython's molecular_weight assumes a 5'
#     phosphate, which adds one HPO3 (about 79.97 Da). The two results differ
#     by that amount for the same sequence.
#   - The legacy melting temperature for sequences of 14 or more bases,
#     64.9 + 41 * (G + C - 16.4) / N, is a Marmur-style approximation with no
#     salt or primer concentration correction. It can differ from the
#     nearest-neighbour value by several degrees for GC-rich or long oligos.
#     It is kept for legacy parity. Use calculate_tm_nn for primer work.
#   - The short-sequence rule, 2 * (A + T) + 4 * (G + C) for fewer than 14
#     bases, is the Wallace rule.
#   - Ambiguous bases (N and other IUPAC codes) are rejected by the mass, GC,
#     and melting temperature functions with ValueError. The legacy code
#     counted N in the length but not in the mass or Tm numerators, producing
#     silently wrong values. That defect is not carried over.
#   - Restriction analysis runs on Biopython's Bio.Restriction. The full known
#     enzyme set, or a named subset, is searched over a linear or circular
#     sequence. Cut positions are one based and point at the first base of the
#     3' fragment, that is the first base after the cut on the forward strand.
#     Circular sequences are searched across the boundary between the last and
#     the first base. Ambiguous IUPAC recognition sites and degenerate enzymes
#     are handled by Biopython, as in the legacy analysis.
#   - Vector assembly from LoxP sites replaces the single LoxP site of a parent
#     vector with the portion of an insert parent vector that lies between its
#     two LoxP sites, flanked by the LoxP sites themselves. The replacement
#     keeps the flanking LoxP sites so the assembled vector remains a
#     recombination vector.
#   - Non-recombinant assembly places the insert between the first 5' site and
#     the last 3' site of the parent, as the legacy code did. Overhangs at the
#     cuts of degenerate enzymes are compared on the bases present, because the
#     enzyme pattern does not fix them.
#   - Hybrid junctions follow the enzyme pattern for unambiguous enzymes. For
#     degenerate enzymes they are built from the bases at the cut. Linkers are
#     placed between each junction and the insert.
#   - Gateway clones accept no linkers, as in the legacy routines.
#   - RNA molecular weight is Biopython's linear RNA weight, a 5' phosphate and
#     3' hydroxyl end group. The legacy constant of 159.0 is not reproduced.
#   - RNA with modified residues (pseudouridine, N1-methylpseudouridine, and
#     5-methylcytidine) has its weight computed from the canonical nucleotide
#     weights plus a methyl group per modified residue. The poly(A) tail adds A
#     residues at the 3' end, and the 5' cap is a mass the caller supplies, since
#     it is not derived here. Added, not legacy.
#   - Template linearisation lists the enzymes that cut a circular template
#     exactly once, outside the ORF, nearest to the ORF end first. Added, not legacy.
#   - RNA GC content, uridine content, and reverse complement are added, not
#     legacy. They use the DNA definitions, with the RNA alphabet, and the
#     reverse complement pairs A with U.
#   - An mRNA ORF check reads the codons in the frame of the ORF start and
#     reports whether the ORF is in frame, starts with AUG, ends with a stop, and
#     has no internal stop. It is added, not legacy.
#   - Splice ORFs map coordinates back onto the original vector by reinserting
#     the removed donor-to-acceptor interval. Reverse ORFs follow the reverse
#     frame rule: length minus end plus one on the reverse complement.
#   - The vector oligo map divides a circular vector into unit angle sectors
#     of 360 degrees divided by the vector length, and draws one arc per
#     prepared feature.
#   - The vector map places base p in the span from (p - 1) to p units, so a
#     feature's arc covers exactly its bases. The legacy map shifted every arc by
#     one base.
#   - Vector map labels: a feature longer than 150 nt gets a 45 degree leader
#     line. Its side follows its start base, and its text follows the side.
#     Shorter features are listed under a heading at the lower left. The legacy
#     routine used radians for the 45 degree leader, and that is corrected.
#
# Known gaps: a codon containing N or another ambiguity code is translated as
# X rather than resolved to the residue it could encode. The legacy fallback
# that searches for the hybrid 5' sequence in the parent is not ported. Linker
# placement in Gateway clones is undecided. The vector map has its circle,
# unit marker, feature arcs, feature labels, and the legend ported. The
# legacy drawMap2 is an unused prototype and is not ported; it could be
# developed later as a second layout. The legend box for fifteen or fewer feature names
# can extend above the top of the page, as the legacy layout does, and that
# needs a decision. The map drawings have not been checked against legacy
# output, and features across the origin of a circular vector are not drawn.
# RNA melting temperature is not ported, since the legacy RNA code has no
# routine for it. Features are stored against sequences but not yet scoped to
# vector or insert types. The database wiring behind the oligo and primer
# inputs is pending; stored sequences, their features, their properties,
# assembly previews, restriction analysis, and GenBank and FASTA exports are
# exposed through the sequence store API.

import io
import math
from contextlib import redirect_stdout
from datetime import date

from Bio.Seq import Seq
from Bio.SeqUtils import MeltingTemp, molecular_weight
from Bio.Restriction import AllEnzymes, Analysis, FormattedSeq, RestrictionBatch
from reportlab.lib.colors import black, darkgray, white
from reportlab.pdfgen.canvas import Canvas


class ProteinSequence:
    """Represents a protein sequence result of an OpenFreezer translation."""

    def __init__(
        self,
        sequence: str = "",
        frame: int = 0,
        start: int = 0,
        end: int = 0,
        peptide_mass: float = 0.0,
        features: "list[SequenceFeature] | None" = None,
        orientation: str = "forward",
    ) -> None:
        """Create a protein sequence record.

        :param sequence: translated protein sequence.
        :param frame: one based translation frame the sequence came from.
        :param start: one based inclusive DNA start coordinate, or -1 when
            the translation did not resolve a start.
        :param end: one based inclusive DNA end coordinate, or -1 when the
            translation did not resolve an end.
        :param peptide_mass: protein molecular weight in kilodaltons.
        :param features: sequence features attached to this translation, as
            from the legacy protein feature defaults when None.
        :param orientation: reading orientation of the sequence, "forward" or
            "reverse"; defaults to "forward" as in the legacy constructor.
        """
        self.sequence = sequence
        self.frame = frame
        self.seq_start = start
        self.seq_end = end
        self.peptide_mass = peptide_mass
        if features is None:
            # The legacy translation always carried the default protein
            # features: cleavage site, miscellaneous, and tag.
            features = [SequenceFeature(name) for name in PROTEIN_FEATURE_TYPES]
        self.features = list(features)
        self.orientation = orientation

    def get_sequence(self) -> str:
        """Return the translated protein sequence.

        :return: protein sequence string, including any terminal stop symbol.
        """
        return self.sequence

    def get_seq_start(self) -> int:
        """Return the one based DNA start coordinate.

        :return: one based inclusive start coordinate, or -1 when unresolved.
        """
        return self.seq_start

    def get_seq_end(self) -> int:
        """Return the one based DNA end coordinate.

        :return: one based inclusive end coordinate, or -1 when unresolved.
        """
        return self.seq_end

    def set_seq_start(self, start: int) -> None:
        """Set the one based DNA start coordinate.

        :param start: one based inclusive start coordinate to assign, or -1
            when the translation did not resolve a start.
        """
        self.seq_start = start

    def set_seq_end(self, end: int) -> None:
        """Set the one based DNA end coordinate.

        :param end: one based inclusive end coordinate to assign, or -1 when
            the translation did not resolve an end.
        """
        self.seq_end = end

    def get_peptide_mass(self) -> float:
        """Return the protein molecular weight in kilodaltons.

        :return: protein molecular weight in kilodaltons.
        """
        return self.peptide_mass

    def set_peptide_mass(self, peptide_mass: float) -> None:
        """Set the protein molecular weight in kilodaltons.

        :param peptide_mass: protein molecular weight in kilodaltons to assign.
        """
        self.peptide_mass = peptide_mass

    def get_frame(self) -> int:
        """Return the one based translation frame of this protein sequence.

        :return: one based translation frame.
        """
        return self.frame

    def set_frame(self, frame: int) -> None:
        """Set the one based translation frame of this protein sequence.

        :param frame: one based translation frame to assign.
        """
        self.frame = frame

    def get_orientation(self) -> str:
        """Return the reading orientation of this protein sequence.

        :return: "forward" or "reverse".
        """
        return self.orientation

    def set_orientation(self, orientation: str) -> None:
        """Set the reading orientation of this protein sequence.

        :param orientation: "forward" or "reverse" to assign.
        """
        self.orientation = orientation

    def to_dict(self) -> dict:
        """Serialize this protein sequence to a JSON compatible dictionary.

        :return: dictionary with the frame relative coordinates and the
            peptide mass.
        :failure: none.
        """
        return {
            "sequence": self.sequence,
            "frame": self.frame,
            "seq_start": self.seq_start,
            "seq_end": self.seq_end,
            "peptide_mass": self.peptide_mass,
        }


class SequenceFeature:
    """Represents one annotated feature on a DNA or protein sequence."""

    def __init__(
        self,
        feature_type: str = "",
        feature_name: str = "",
        start: int = 0,
        end: int = 0,
        direction: str = "forward",
        descriptor_type: str = "",
        descriptor_name: str = "",
    ) -> None:
        """Create a feature with its type, name, coordinates, and descriptors.

        The size is the absolute difference between the end and start
        coordinates, as in the legacy calculation.

        :param feature_type: feature category, for example "Promoter"; empty
            for the default protein features.
        :param feature_name: feature value, for example "lacO1"; empty when the
            feature carries no value.
        :param start: one based inclusive feature start coordinate, or zero
            when the feature has no resolved position.
        :param end: one based inclusive feature end coordinate, or zero when
            the feature has no resolved position.
        :param direction: reading direction of the feature, "forward" or
            "reverse"; defaults to "forward" as in the legacy constructor.
        :param descriptor_type: descriptor category such as "Tag Position".
        :param descriptor_name: descriptor value such as "N-terminus".
        """
        self.feature_type = feature_type
        self.feature_name = feature_name
        self.start = start
        self.end = end
        self.direction = direction
        self.descriptor_type = descriptor_type
        self.descriptor_name = descriptor_name
        self.size = abs(end - start)

    def get_feature_type(self) -> str:
        """Return the feature type.

        :return: feature category such as "Promoter".
        """
        return self.feature_type

    def set_feature_type(self, feature_type: str) -> None:
        """Set the feature type.

        :param feature_type: feature category to assign.
        """
        self.feature_type = feature_type

    def get_feature_name(self) -> str:
        """Return the feature name.

        :return: feature value such as "lacO1"; empty when the feature carries
            no value.
        """
        return self.feature_name

    def set_feature_name(self, feature_name: str) -> None:
        """Set the feature name.

        :param feature_name: feature value to assign.
        """
        self.feature_name = feature_name

    def get_feature_start(self) -> int:
        """Return the one based inclusive feature start coordinate.

        :return: one based inclusive start coordinate, or zero when unresolved.
        """
        return self.start

    def set_feature_start(self, start: int) -> None:
        """Set the one based inclusive feature start coordinate.

        :param start: one based inclusive start coordinate to assign.
        """
        self.start = start

    def get_feature_end(self) -> int:
        """Return the one based inclusive feature end coordinate.

        :return: one based inclusive end coordinate, or zero when unresolved.
        """
        return self.end

    def set_feature_end(self, end: int) -> None:
        """Set the one based inclusive feature end coordinate.

        :param end: one based inclusive end coordinate to assign.
        """
        self.end = end

    def get_feature_direction(self) -> str:
        """Return the reading direction of the feature.

        :return: "forward" or "reverse".
        """
        return self.direction

    def set_feature_direction(self, direction: str) -> None:
        """Set the reading direction of the feature.

        :param direction: "forward" or "reverse" to assign.
        """
        self.direction = direction

    def get_feature_size(self) -> int:
        """Return the size of the feature.

        :return: absolute difference between the end and start coordinates, as
            in the legacy calculation.
        """
        return self.size

    def set_feature_size(self, size: int) -> None:
        """Set the size of the feature.

        :param size: feature size to assign.
        """
        self.size = size

    def get_feature_descriptor_type(self) -> str:
        """Return the descriptor type of the feature.

        :return: descriptor category such as "Tag Position"; empty when the
            feature has no descriptor.
        """
        return self.descriptor_type

    def set_feature_descriptor_type(self, descriptor_type: str) -> None:
        """Set the descriptor type of the feature.

        :param descriptor_type: descriptor category to assign.
        """
        self.descriptor_type = descriptor_type

    def get_feature_descriptor_name(self) -> str:
        """Return the descriptor name of the feature.

        :return: descriptor value such as "N-terminus"; empty when the feature
            has no descriptor.
        """
        return self.descriptor_name

    def set_feature_descriptor_name(self, descriptor_name: str) -> None:
        """Set the descriptor name of the feature.

        :param descriptor_name: descriptor value to assign.
        """
        self.descriptor_name = descriptor_name

    def to_dict(self) -> dict:
        """Serialize this feature to a JSON compatible dictionary.

        :return: dictionary with the feature fields and coordinates.
        :failure: none.
        """
        return {
            "type": self.feature_type,
            "name": self.feature_name,
            "start": self.start,
            "end": self.end,
            "direction": self.direction,
            "size": self.size,
            "descriptor_type": self.descriptor_type,
            "descriptor_name": self.descriptor_name,
        }


# Amino acid assigned to each DNA triplet. Mirrors the legacy ProteinHandler
# codon table, which matches the standard genetic code (NCBI table 1).
_TRIPLET_TABLE = {
    "TTT": "F", "TCT": "S", "TAT": "Y", "TGT": "C", "TTC": "F", "TCC": "S", "TAC": "Y", "TGC": "C",
    "TTA": "L", "TCA": "S", "TAA": "*", "TGA": "*", "TTG": "L", "TCG": "S", "TAG": "*", "TGG": "W",
    "CTT": "L", "CCT": "P", "CAT": "H", "CGT": "R", "CTC": "L", "CCC": "P", "CAC": "H", "CGC": "R",
    "CTA": "L", "CCA": "P", "CAA": "Q", "CGA": "R", "CTG": "L", "CCG": "P", "CAG": "Q", "CGG": "R",
    "ATT": "I", "ACT": "T", "AAT": "N", "AGT": "S", "ATC": "I", "ACC": "T", "AAC": "N", "AGC": "S",
    "ATA": "I", "ACA": "T", "AAA": "K", "AGA": "R", "ATG": "M", "ACG": "T", "AAG": "K", "AGG": "R",
    "GTT": "V", "GCT": "A", "GAT": "D", "GGT": "G", "GTC": "V", "GCC": "A", "GAC": "D", "GGC": "G",
    "GTA": "V", "GCA": "A", "GAA": "E", "GGA": "G", "GTG": "V", "GCG": "A", "GAG": "E", "GGG": "G",
}

# Nucleoside monophosphate weights for the four canonical RNA bases, and the
# weight removed at each phosphodiester link, both taken from Biopython so the
# modified weight stays on the same convention as calculate_mw_rna.
_RNA_NUCLEOTIDE_MASSES = {base: molecular_weight(base, "RNA", circular=False) for base in "ACGU"}
_RNA_LINK_WATER_MASS = 2 * _RNA_NUCLEOTIDE_MASSES["A"] - molecular_weight("AA", "RNA", circular=False)

# Residue tokens for RNA with modified bases, as used in mRNA vaccine designs.
# A residue token is a canonical base or a modified one. PSI is pseudouridine,
# an isomer of uridine, so it weighs the same. M1PSI is N1-methylpseudouridine,
# and M5C is 5-methylcytidine: each adds one methyl group, CH2, to its parent.
_RNA_METHYL_MASS = 14.01565
_RNA_TOKEN_PARENT = {"A": "A", "C": "C", "G": "G", "U": "U", "PSI": "U", "M1PSI": "U", "M5C": "C"}
_RNA_TOKEN_METHYLS = {"A": 0, "C": 0, "G": 0, "U": 0, "PSI": 0, "M1PSI": 1, "M5C": 1}

# Average residue masses in Daltons, used by the legacy peptide mass
# calculation. These are residue masses (free amino acid minus water), so
# adding one water mass to the sum gives the chain mass.
_AMINO_ACID_MASSES = {
    "A": 71.08, "C": 103.14, "D": 115.09, "E": 129.12, "F": 147.18, "G": 57.05, "H": 137.14, "I": 113.16,
    "K": 128.17, "L": 113.16, "M": 131.19, "N": 114.1, "P": 97.12, "Q": 128.13, "R": 156.19, "S": 87.08,
    "T": 101.11, "V": 99.13, "W": 186.21, "Y": 163.18,
}

_WATER_MASS = 18.0

# Nearest-neighbour conditions used by calculate_tm_nn. These match the
# Biopython defaults for an oligo in excess of a non self complementary
# partner: 50 mM sodium, 250 nM oligo, no second strand.
_NN_SODIUM_MM = 50
_NN_OLIGO_NM = 250
_NN_MIN_LENGTH = 8

_MW_BASE_MASSES = {"A": 313.209, "G": 329.208, "C": 289.184, "T": 304.196}
_MW_FRAGMENT_CORRECTION = 61.964

# Restriction batch over the full known enzyme set, as used by the legacy
# OpenFreezer restriction analysis over all enzymes. The batch caches its
# search results per sequence, which keeps repeated full-set analyses cheap.
_ALL_ENZYMES_BATCH = RestrictionBatch(AllEnzymes)

# The loxP site sequence used by the recombination vector assembly, as in the
# legacy OpenFreezer constructRecombSequence routine.
_LOXP_SEQUENCE = "ATAACTTCGTATAGCATACATTATACGAAGTTAT"

# Vector oligo map drawing constants, as in the legacy OpenFreezer
# oligos_vector_map routine.
_MAP_PAGE_SIZE = (1500, 1500)
_MAP_ORIGIN_X = 750.0
_MAP_ORIGIN_Y = 750.0
_MAP_RADIUS = 200.0
_MAP_SEQUENCING_PRIMER_COLOR = "#7cfc00"

# Feature types carried by the legacy OpenFreezer sequence classes, ported
# from the DNA, protein, and RNA feature name lists in cgi/sequence.py. The
# DNA list covers cloning sites, linkers, inserts, and the expression
# features; the protein list carries the default features of a translation;
# the RNA list is empty in the legacy code.
DNA_FEATURE_TYPES = (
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
)

PROTEIN_FEATURE_TYPES = ("Cleavage Site", "Miscellaneous", "Tag")

RNA_FEATURE_TYPES = ()


def _codon_residue(codon: str) -> str | None:
    """Return the residue for one codon, or None when the codon is incomplete.

    A complete codon that is not in the standard table, such as a codon with
    N or another ambiguity code, is returned as X. Every codon therefore keeps
    one residue, so the protein positions stay aligned with the codon
    positions and the coordinates derived from them map back onto the DNA.

    :param codon: up to three upper cased nucleotides.
    :return: the one letter residue, "*" for a stop, "X" for an ambiguous
        codon, or None when fewer than three nucleotides remain.
    """
    if len(codon) < 3:
        return None
    return _TRIPLET_TABLE.get(codon, "X")


def _legacy_float_text(value: float) -> str:
    """Format a float the way the legacy Python 2 str() did.

    Python 2 printed a float with twelve significant digits and kept a
    trailing ".0" on whole numbers, so that report values match the legacy
    text rather than Python 3's shortest repr.

    :param value: float to format.
    :return: the legacy style text of the value.
    """
    text = "%.12g" % value
    if not any(char in text for char in ".eEn"):
        text += ".0"
    return text


def _is_cdna_feature(feature_type: str) -> bool:
    """Return True when a feature type names the cDNA insert.

    The taxonomy calls the feature "cDNA". The legacy code compared against
    "cdna insert", a name the taxonomy never uses, so the cDNA was never
    recognized. Both names are accepted here.

    :param feature_type: feature type as stored, in any case.
    :return: True for "cDNA" or "cDNA Insert", in any case.
    """
    return (feature_type or "").lower() in ("cdna", "cdna insert")


def _feature_overlap_label(feature_type: str, feature_name: str) -> str:
    """Return the label a feature carries in a vector overlap listing.

    The labels follow the legacy overlap listings. The legacy code compared
    against "polya" and "origin", which the taxonomy never uses, so polyA and
    origin features were labelled by name alone. The taxonomy names are used
    here.

    :param feature_type: feature type from the DNA feature taxonomy.
    :param feature_name: feature value, for example "lacO1".
    :return: the display label, such as "Laco1 promoter" or "Ampicillin tag".
    """
    kind = (feature_type or "").lower()
    name = (feature_name or "").title()
    if _is_cdna_feature(kind):
        return "cDNA"
    if kind == "promoter":
        return name + " promoter"
    if kind in ("5' cloning site", "3' cloning site"):
        return name + " cloning site"
    if kind == "restriction site":
        return name + " restriction site"
    if kind == "intron":
        return name + " intron"
    if kind == "polya tail":
        return name + " polyA"
    if kind == "origin of replication":
        return name + " ori."
    if kind == "tag":
        return name + " tag"
    if kind == "transcription terminator":
        return name + " tscn. ter."
    return name


# Gateway site sequences, as in the legacy entryVectorSequence and
# expressionVectorSequence routines. The attP and attB sites carry the
# boundaries that the insert is trimmed to, and the attR sites are the
# destination vector sites that the entry clone replaces.
_GATEWAY_ATTB1_START = "gtacaaaaaa"
_GATEWAY_ATTB1_END = "gttggcacc"
_GATEWAY_ATTP1_START = "CCAACTTT"
_GATEWAY_ATTP1_END = "GTACAAAAAA"
_GATEWAY_ATTB2_START = "tacccaac"
_GATEWAY_ATTB2_END = "TTTCTTGTAC"
_GATEWAY_ATTP2_START = "TTCAGCTTT"
_GATEWAY_ATTP2_MIDDLE = "CTTGTAC"
_GATEWAY_ATTP2_END = "AAAGTTGGCATTATAA"
_GATEWAY_ATTR1_CORE = "TTTGTACAAAAAA"
_GATEWAY_ATTR2_CORE = "TTTCTTGTAC"

# Vector map drawing constants, as in the legacy drawMap routine of
# vector_map.py: a 1000 by 1000 page with the circle of radius 200 centred at
# (500, 470), and a line width of 10 for the feature arcs.
_VECTOR_MAP_PAGE_SIZE = (1000, 1000)
_VECTOR_MAP_ORIGIN_X = 500.0
_VECTOR_MAP_ORIGIN_Y = 470.0
_VECTOR_MAP_RADIUS = 200.0
_VECTOR_MAP_ARC_WIDTH = 10

# Vector map label and legend constants, as in the legacy drawMap routine.
# Features longer than 150 nt are labelled on the map with a leader line; the
# rest are listed under the heading at the lower left. The leader runs 50 units
# across and 55 units up or down, at 45 degrees.
_VECTOR_MAP_SHORT_FEATURE_NT = 150
_VECTOR_MAP_LEADER_DX = 50.0
_VECTOR_MAP_LEADER_DY = 55.0
_VECTOR_MAP_LEADER_ANGLE = 45.0
_VECTOR_MAP_LABEL_ORIGIN = (40.0, 910.0)
_VECTOR_MAP_LEGEND_ORIGIN = (800.0, 985.0)
_VECTOR_MAP_FIXED_LEGEND = (
    ("5' Cloning Site", "5' CLONING SITE"),
    ("3' Cloning Site", "3' CLONING SITE"),
    ("5' Linker", "5' LINKER"),
    ("3' Linker", "3' LINKER"),
)

class VectorConstructionError(ValueError):
    """Raised when a vector cannot be assembled from its parent and insert.

    The legacy OpenFreezer construction routines raised one exception class
    per failure. They are carried here as one error type with a message that
    names the failure, which keeps the service surface small.
    """


def _cloning_enzyme(name: str):
    """Return the Biopython enzyme for a cloning site name.

    :param name: enzyme name, as used by Biopython, for example "EcoRI".
    :return: the Biopython enzyme object.
    :failure: raises VectorConstructionError when the name is not a known enzyme.
    """
    try:
        return RestrictionBatch([name]).get(name)
    except ValueError as exc:
        raise VectorConstructionError("Unknown cloning site enzyme '" + str(name) + "'.") from exc


class SequenceService:
    """Computes sequence properties for reagents and vectors."""

    # ------------------------------------------------------------------
    # Sequence preparation
    # ------------------------------------------------------------------

    @staticmethod
    def squeeze(sequence: str) -> str:
        """Filter a sequence down to nucleotide characters.

        The legacy DNAHandler kept the characters A, C, G, T and their
        lowercase forms, plus the ambiguous nucleotide N and its lowercase
        form, dropping all other characters. This filter is used for storage
        normalization. The calculation functions do not use it because it
        silently drops characters they should reject.

        :param sequence: input sequence that may contain non nucleotide
            characters.
        :return: filtered sequence retaining only nucleotide characters.
        """
        allowed = ("A", "a", "C", "c", "G", "g", "T", "t", "N", "n")
        return "".join(char for char in sequence if char in allowed)

    @staticmethod
    def _unambiguous_dna(sequence: str) -> str:
        """Normalize a DNA string to uppercase ACGT and reject anything else.

        Whitespace is removed because sequences are often pasted with line
        breaks. Any other character, including N and IUPAC codes, raises.

        :param sequence: DNA string, possibly containing whitespace.
        :return: uppercase string containing only A, C, G, and T.
        :failure: raises ValueError naming the first offending character.
        """
        cleaned = "".join(sequence.split()).upper()
        for char in cleaned:
            if char not in "ACGT":
                hint = " Use calculate_mw_rna for RNA." if char == "U" else ""
                raise ValueError(f"Unsupported character '{char}' in DNA sequence; only A, C, G, and T are allowed.{hint}")
        return cleaned

    @staticmethod
    def _unambiguous_rna(sequence: str) -> str:
        """Normalize an RNA string to uppercase ACGU and reject anything else.

        Whitespace is removed, as for DNA. Any other character, including T, N,
        and IUPAC codes, raises, so a DNA sequence is not weighed as RNA.

        :param sequence: RNA string, possibly containing whitespace.
        :return: uppercase string containing only A, C, G, and U.
        :failure: raises ValueError naming the first offending character.
        """
        cleaned = "".join(sequence.split()).upper()
        for char in cleaned:
            if char not in "ACGU":
                raise ValueError(f"Unsupported character '{char}' in RNA sequence; only A, C, G, and U are allowed.")
        return cleaned

    # ------------------------------------------------------------------
    # GC content
    # ------------------------------------------------------------------

    @staticmethod
    def calculate_gc(sequence: str) -> float:
        """Calculate the GC content of an unambiguous DNA sequence as a percentage.

        :param sequence: input DNA sequence containing only A, C, G, and T
            (whitespace is ignored).
        :return: GC percentage rounded to two decimals, or 0 when the sequence
            is empty.
        :failure: raises ValueError when the sequence contains N or any other
            character outside A, C, G, and T.
        """
        seq = SequenceService._unambiguous_dna(sequence)
        if len(seq) == 0:
            return 0
        gc_cont = 100 * (seq.count("G") + seq.count("C")) / len(seq)
        return round(gc_cont, 2)

    # ------------------------------------------------------------------
    # Molecular weight
    # ------------------------------------------------------------------

    @staticmethod
    def calculate_mw(sequence: str) -> float:
        """Calculate the molecular weight of a linear single stranded DNA oligo.

        The mass uses the 5' hydroxyl convention described in the module
        comment. It is not the Biopython convention, which adds a 5'
        phosphate.

        :param sequence: input DNA sequence containing only A, C, G, and T.
        :return: molecular weight in Daltons rounded to two decimals, or -1
            when the sequence is empty.
        :failure: raises ValueError when the sequence contains N or any other
            character outside A, C, G, and T.
        """
        seq = SequenceService._unambiguous_dna(sequence)
        if len(seq) == 0:
            return -1

        base_weight = sum(seq.count(base) * mass for base, mass in _MW_BASE_MASSES.items())
        return round(base_weight - _MW_FRAGMENT_CORRECTION, 2)

    @staticmethod
    def find_linearisation_sites(sequence: str, orf_start: int, orf_end: int) -> list[dict]:
        """Return the enzymes that can linearise a circular template after its ORF.

        In vitro transcription needs the template cut once, just after the 3' end
        of the transcript, so that the polymerase stops there. A candidate enzyme
        must cut the whole circular template exactly once, and that cut must lie
        outside the ORF, so the coding sequence is not cut. Each candidate is
        reported with the distance from the ORF end to its cut, going around the
        circle, so the lab can choose the one closest to the poly(A) tail.

        The cut position is the first base after the cut, as Biopython gives it.
        A cut is inside the ORF when it lies after the ORF start and no later than
        the ORF end. The check does not look at whether the recognition site itself
        overlaps the ORF; that is left to the reviewer.

        :param sequence: DNA of the circular template. Whitespace is ignored.
        :param orf_start: one based inclusive first base of the ORF.
        :param orf_end: one based inclusive last base of the ORF.
        :return: list of dicts with "enzyme", "cut" (one based position of the
            first base after the cut), and "distance" (bases from the ORF end to
            the cut, going around the circle). Sorted by distance, nearest first.
        :failure: raises ValueError for coordinates outside the template, and for
            characters outside the IUPAC nucleotide alphabet.
        """
        cleaned = "".join((sequence or "").split()).upper()
        if not (1 <= orf_start <= orf_end <= len(cleaned)):
            raise ValueError("ORF coordinates must satisfy 1 <= start <= end <= template length.")
        sites = SequenceService.find_restriction_sites(cleaned, linear=False)
        length = len(cleaned)
        candidates = []
        for enzyme, cuts in sites.items():
            if len(cuts) != 1:
                continue
            cut = cuts[0]
            if orf_start < cut <= orf_end:
                continue
            distance = (cut - 1 - orf_end) % length
            candidates.append({"enzyme": enzyme, "cut": cut, "distance": distance})
        return sorted(candidates, key=lambda candidate: (candidate["distance"], candidate["enzyme"]))

    # ------------------------------------------------------------------
    # RNA composition and checks
    # ------------------------------------------------------------------

    @staticmethod
    def calculate_gc_rna(sequence: str) -> float:
        """Calculate the GC content of an RNA sequence as a percentage.

        The definition is the DNA one: the share of G and C bases. It is added
        for RNA, not taken from the legacy code, which has no RNA GC routine.

        :param sequence: RNA sequence containing only A, C, G, and U (whitespace is
            ignored).
        :return: GC percentage rounded to two decimals, or 0 when empty.
        :failure: raises ValueError for any character outside A, C, G, and U.
        """
        seq = SequenceService._unambiguous_rna(sequence)
        if len(seq) == 0:
            return 0
        return round(100 * (seq.count("G") + seq.count("C")) / len(seq), 2)

    @staticmethod
    def calculate_uridine_content_rna(sequence: str) -> float:
        """Calculate the uridine content of an RNA sequence as a percentage.

        Uridine content is the share of U bases. Vaccine designs report it because
        uridine-rich transcripts are recognised by innate immune sensors.

        :param sequence: RNA sequence containing only A, C, G, and U (whitespace is
            ignored).
        :return: uridine percentage rounded to two decimals, or 0 when empty.
        :failure: raises ValueError for any character outside A, C, G, and U.
        """
        seq = SequenceService._unambiguous_rna(sequence)
        if len(seq) == 0:
            return 0
        return round(100 * seq.count("U") / len(seq), 2)

    @staticmethod
    def reverse_complement_rna(sequence: str) -> str:
        """Return the reverse complement of an RNA sequence, in upper case.

        A pairs with U and G with C. The DNA reverse complement returns lower case
        because the legacy code did; RNA has no legacy routine, so it returns upper
        case to match the RNA alphabet.

        :param sequence: RNA sequence containing only A, C, G, and U (whitespace is
            ignored).
        :return: the reverse complement, upper case.
        :failure: raises ValueError for any character outside A, C, G, and U.
        """
        seq = SequenceService._unambiguous_rna(sequence)
        pairs = {"A": "U", "U": "A", "G": "C", "C": "G"}
        return "".join(pairs[base] for base in reversed(seq))

    @staticmethod
    def check_mrna_orf(sequence: str, orf_start: int, orf_end: int) -> dict:
        """Check the open reading frame of an mRNA design.

        The checks are the ones a design review makes: the ORF has a length that
        is a multiple of three, starts with AUG, ends with a stop codon, and has
        no stop codon inside it. The ORF is read as the codons from its start, in
        the frame of its first base. The ORF is given by one based inclusive
        coordinates, so the whole transcript can be passed with the ORF inside it.

        :param sequence: RNA sequence containing only A, C, G, and U.
        :param orf_start: one based inclusive first base of the ORF.
        :param orf_end: one based inclusive last base of the ORF.
        :return: dict with "length" (in bases), "in_frame", "starts_with_aug",
            "ends_with_stop", "internal_stops", and "valid", which is true when all
            the checks pass.
        :failure: raises ValueError for an invalid sequence or coordinates that do
            not satisfy 1 <= start <= end <= length.
        """
        seq = SequenceService._unambiguous_rna(sequence)
        if not (1 <= orf_start <= orf_end <= len(seq)):
            raise ValueError("ORF coordinates must satisfy 1 <= start <= end <= sequence length.")
        orf = seq[orf_start - 1 : orf_end].replace("U", "T")
        length = len(orf)
        in_frame = length % 3 == 0
        codons = [orf[index : index + 3] for index in range(0, length - length % 3, 3)]
        internal_stops = sum(1 for codon in codons[:-1] if _TRIPLET_TABLE.get(codon) == "*")
        starts_with_aug = orf[:3] == "ATG"
        ends_with_stop = bool(codons) and _TRIPLET_TABLE.get(codons[-1]) == "*"
        return {
            "length": length,
            "in_frame": in_frame,
            "starts_with_aug": starts_with_aug,
            "ends_with_stop": ends_with_stop,
            "internal_stops": internal_stops,
            "valid": in_frame and starts_with_aug and ends_with_stop and internal_stops == 0,
        }

    # ------------------------------------------------------------------
    # RNA molecular weight
    # ------------------------------------------------------------------

    @staticmethod
    def calculate_mw_rna_modified(
        residues: list[str],
        polya_length: int = 0,
        cap_mass: float = 0.0,
    ) -> float:
        """Calculate the molecular weight of an RNA with modified residues, and its tail and cap.

        The residues are given as tokens: A, C, G and U, and the modified tokens
        PSI (pseudouridine), M1PSI (N1-methylpseudouridine) and M5C (5-methylcytidine).
        Each nucleoside monophosphate weight comes from Biopython, and each link
        removes one water, as Biopython's linear RNA weight does, so an unmodified
        sequence gives the same weight as calculate_mw_rna. Modified residues add a
        methyl group, CH2, to the weight of their parent.

        A poly(A) tail of the given length is added to the 3' end as extra A
        residues. The 5' cap is a mass the caller supplies with cap_mass, because
        the mass depends on the cap structure and is not derived here. The default
        of zero gives the weight without a cap.

        :param residues: residue tokens of the coding and untranslated sequence,
            in order from 5' to 3'.
        :param polya_length: number of A residues in the 3' poly(A) tail, zero or more.
        :param cap_mass: mass in Daltons that the 5' cap adds to the molecule.
        :return: molecular weight in Daltons rounded to two decimals, or 0 when
            there are no residues and no tail.
        :failure: raises ValueError for an unknown token or a negative tail length.
        """
        if polya_length < 0:
            raise ValueError("The poly(A) tail length cannot be negative.")
        tokens = list(residues) + ["A"] * polya_length
        for token in tokens:
            if token not in _RNA_TOKEN_PARENT:
                raise ValueError(f"Unknown RNA residue token '{token}'.")
        if not tokens:
            return 0
        weight = 0.0
        for token in tokens:
            parent_mass = _RNA_NUCLEOTIDE_MASSES[_RNA_TOKEN_PARENT[token]]
            weight += parent_mass + _RNA_TOKEN_METHYLS[token] * _RNA_METHYL_MASS
        weight -= (len(tokens) - 1) * _RNA_LINK_WATER_MASS
        return round(weight + cap_mass, 2)

    @staticmethod
    def calculate_mw_rna(sequence: str) -> float:
        """Calculate the molecular weight of a linear single stranded RNA.

        The weight is Biopython's linear RNA weight, which is the sum of the
        nucleotide weights less one water per phosphodiester link. That is a
        chain with a 5' phosphate and a 3' hydroxyl. The port uses Biopython
        directly, so the two always agree.

        The legacy calculateMW_RNA routine used the DNA residue masses for A, G
        and C, although its own comment gives the RNA residue masses. It also
        added a constant of 159.0 that matches no end group convention that could
        be identified. Neither is carried over.

        :param sequence: RNA sequence containing only A, C, G, and U (whitespace is
            ignored). An empty sequence gives 0, as the legacy routine did.
        :return: molecular weight in Daltons rounded to two decimals.
        :failure: raises ValueError when the sequence contains T, N, or any other
            character outside A, C, G, and U.
        """
        seq = SequenceService._unambiguous_rna(sequence)
        if len(seq) == 0:
            return 0
        return round(molecular_weight(seq, "RNA", circular=False), 2)

    # ------------------------------------------------------------------
    # Melting temperature
    # ------------------------------------------------------------------

    @staticmethod
    def calculate_tm(sequence: str) -> float:
        """Calculate the legacy melting temperature of a DNA sequence.

        The Wallace rule applies below 14 bases and the Marmur-style
        approximation applies from 14 bases upward. Both are the legacy
        OpenFreezer formulas. Neither corrects for salt or primer
        concentration. For primer work use calculate_tm_nn.

        :param sequence: input DNA sequence containing only A, C, G, and T.
        :return: melting temperature in degrees Celsius rounded to two
            decimals, or -1 when the sequence is empty.
        :failure: raises ValueError when the sequence contains N or any other
            character outside A, C, G, and T.
        """
        seq = SequenceService._unambiguous_dna(sequence)
        if len(seq) == 0:
            return -1

        seq_len = float(len(seq))
        num_a = float(seq.count("A"))
        num_c = float(seq.count("C"))
        num_g = float(seq.count("G"))
        num_t = float(seq.count("T"))

        if seq_len < 14.0:
            tm = 2 * (num_a + num_t) + 4 * (num_g + num_c)
        else:
            tm = 64.9 + 41.0 * (num_g + num_c - 16.4) / seq_len

        return round(tm, 2)

    @staticmethod
    def calculate_tm_nn(sequence: str) -> float:
        """Calculate the nearest-neighbour melting temperature of a DNA oligo.

        Uses Biopython's Tm_NN with 50 mM sodium, 250 nM oligo, and no second
        strand, which are the conditions listed in the module comment. This is
        the recommended estimate for primer work.

        :param sequence: input DNA sequence containing only A, C, G, and T.
        :return: melting temperature in degrees Celsius rounded to two
            decimals.
        :failure: raises ValueError when the sequence is shorter than 8 bases,
            because Biopython returns meaningless values for very short
            sequences (for example, -41 for ATGC), or when the sequence
            contains characters outside A, C, G, and T.
        """
        seq = SequenceService._unambiguous_dna(sequence)
        if len(seq) < _NN_MIN_LENGTH:
            raise ValueError(f"Nearest-neighbour Tm needs at least {_NN_MIN_LENGTH} bases.")
        return round(
            MeltingTemp.Tm_NN(seq, Na=_NN_SODIUM_MM, dnac1=_NN_OLIGO_NM, dnac2=0),
            2,
        )

    # ------------------------------------------------------------------
    # Reverse complement
    # ------------------------------------------------------------------

    @staticmethod
    def reverse_complement(sequence: str) -> str:
        """Return the reverse complement of a DNA sequence.

        The complement is computed with Biopython, which also handles N and
        IUPAC codes. The result is lower cased to match the legacy output.

        :param sequence: input DNA sequence.
        :return: reverse complement of the sequence, lower cased.
        """
        return str(Seq(sequence).reverse_complement()).lower()

    # ------------------------------------------------------------------
    # Peptide mass
    # ------------------------------------------------------------------

    @staticmethod
    def calculate_peptide_mass(protein: str) -> float:
        """Calculate the molecular weight of a protein sequence.

        The mass is the sum of residue masses plus one water mass, returned in
        kilodaltons. The chain ends at the first stop symbol. Ambiguous B and
        Z resolve to D and E as in the legacy code. A sequence containing X
        returns 0.0, which is the legacy behaviour and is preserved for
        parity.

        :param protein: input protein sequence (whitespace is ignored).
        :return: protein molecular weight in kilodaltons, or 0.0 for an empty
            sequence or one containing X.
        :failure: raises ValueError for any character that is not a standard
            amino acid, B, Z, X, or a stop symbol.
        """
        seq = "".join(protein.split()).upper()
        if len(seq) == 0 or "X" in seq:
            return 0.0

        mw = 0.0
        for aa in seq:
            if aa == "*":
                break
            if aa in _AMINO_ACID_MASSES:
                mw += _AMINO_ACID_MASSES[aa]
            elif aa == "B":
                mw += _AMINO_ACID_MASSES["D"]
            elif aa == "Z":
                mw += _AMINO_ACID_MASSES["E"]
            else:
                raise ValueError(f"Unsupported character '{aa}' in protein sequence.")

        mw += _WATER_MASS
        return mw / 1000

    # ------------------------------------------------------------------
    # Translation
    # ------------------------------------------------------------------

    @staticmethod
    def translate(sequence: str, frame: int, open_closed: str) -> ProteinSequence | None:
        """Translate a DNA sequence in one frame and resolve its ORF.

        The translation mode is selected by the legacy open/closed value.
        Recognized modes are ``open with atg``, ``open no atg``, ``closed
        with atg``, ``closed no atg``, ``special cdna with utrs``, and
        ``non-coding`` or ``none``. A codon containing N or another character
        outside A, C, G, and T is translated as X, so the residue positions
        stay aligned with the DNA. An unrecognized mode returns an empty
        translation with coordinates of -1.

        Closed modes must reach a stop codon. A closed translation that runs
        off the end of the sequence has no resolved end and is discarded.

        :param sequence: input DNA sequence.
        :param frame: one based translation frame.
        :param open_closed: open/closed mode string.
        :return: ProteinSequence carrying the translated sequence and its DNA
            coordinates, or None when a closed mode finds no stop codon or the
            special cDNA mode finds no stop codon. The non coding mode returns
            an empty translation.
        """
        protein = ""
        start = frame - 1
        seq = (sequence or "").upper()
        seq_len = len(seq)
        seq_start = -1
        seq_end = -1
        mode = (open_closed or "").lower()

        if mode == "open with atg":
            while start < seq_len:
                codon = seq[start : start + 3]
                residue = _codon_residue(codon)
                if residue is None:
                    break
                if codon != "ATG" and len(protein) == 0:
                    start += 3
                elif residue == "*":
                    protein = ""
                    seq_start = -1
                    break
                else:
                    if codon == "ATG" and len(protein) == 0:
                        seq_start = start + 1
                    protein += residue
                    start += 3
            seq_end = seq_start + len(protein) * 3 - 1

        elif mode in ("open no atg", "open, no atg"):
            seq_start = frame
            while start < seq_len:
                codon = seq[start : start + 3]
                residue = _codon_residue(codon)
                if residue is None:
                    break
                if residue == "*":
                    protein = ""
                    break
                protein += residue
                start += 3
            seq_end = seq_start + len(protein) * 3 - 1

        elif mode == "closed with atg":
            while start < seq_len:
                codon = seq[start : start + 3]
                residue = _codon_residue(codon)
                if residue is None:
                    break
                if codon != "ATG" and len(protein) == 0:
                    start += 3
                elif codon == "ATG" and len(protein) == 0:
                    seq_start = start + 1
                    protein += residue
                    start += 3
                else:
                    protein += residue
                    if residue != "*":
                        start += 3
                    else:
                        seq_end = start + 3
                        break
            if seq_end < 0:
                return None

        elif mode in ("closed, no atg", "closed no atg"):
            seq_start = frame
            while start < seq_len:
                codon = seq[start : start + 3]
                residue = _codon_residue(codon)
                if residue is None:
                    break
                protein += residue
                if residue != "*":
                    start += 3
                else:
                    seq_end = start + 3
                    break
            if seq_end < 0:
                return None

        elif mode == "special cdna with utrs":
            while start < seq_len:
                codon = seq[start : start + 3]
                residue = _codon_residue(codon)
                if residue is None:
                    break
                protein += residue
                start += 3
            if "*" not in protein:
                return None
            # Stop terminated segments are visited from the 3' end. Each
            # segment contributes the portion from its first Met, and only a
            # strictly longer candidate replaces the current one, as in the
            # legacy routine. The tail after the last stop is not a candidate.
            original = protein
            stops = [index for index, residue in enumerate(original) if residue == "*"]
            previous_stops = [-1] + stops[:-1]
            longest = -1
            longest_start = -1
            longest_stop = -1
            for previous, stop in reversed(list(zip(previous_stops, stops))):
                met = original.find("M", previous + 1, stop)
                if met >= 0 and stop - met > longest:
                    longest = stop - met
                    longest_start = met
                    longest_stop = stop
            if longest_start >= 0:
                protein = original[longest_start : longest_stop + 1]
                seq_start = longest_start * 3 + frame
                seq_end = seq_start + len(protein) * 3 - 1
            else:
                protein = ""

        elif mode in ("non-coding", "none"):
            pass

        if not protein:
            seq_start = -1
            seq_end = -1

        return ProteinSequence(protein, frame, seq_start, seq_end)

    @staticmethod
    def translate_all(sequence: str, open_closed: str) -> ProteinSequence | None:
        """Translate all frames and return the longest ORF.

        :param sequence: input DNA sequence.
        :param open_closed: open/closed mode string.
        :return: ProteinSequence for the longest ORF, or None when no frame
            yields a qualifying translation.
        """
        if not open_closed or not sequence:
            return None

        longest = None
        longest_length = 0

        for frame in range(1, 4):
            prot_entry = SequenceService.translate(sequence, frame, open_closed)
            if not prot_entry:
                continue
            peptide_seq = prot_entry.get_sequence()
            seq_start = prot_entry.get_seq_start()
            seq_end = prot_entry.get_seq_end()
            if len(peptide_seq) > 0 and seq_start > 0 and seq_end > 0:
                if len(peptide_seq) > longest_length:
                    longest_length = len(peptide_seq)
                    longest = prot_entry

        return longest

    @staticmethod
    def find_insert_cdna(insert_sequence: str, cdna_start: int, cdna_end: int) -> str:
        """Return the cDNA portion of an insert sequence between two bounds.

        The coordinates are one based and inclusive, as in the legacy
        findInsertCDNASequence routine, so the slice begins one character
        before the start coordinate and ends at the end coordinate.

        :param insert_sequence: DNA sequence of the insert, as stored.
        :param cdna_start: one based inclusive start coordinate of the cDNA
            portion within the insert sequence.
        :param cdna_end: one based inclusive end coordinate of the cDNA
            portion within the insert sequence.
        :return: the cDNA substring between the two coordinates, or empty
            when the end coordinate is not positive.
        :failure: raises ValueError when the end coordinate is positive and the
            start coordinate is below one. The legacy code allowed a start of
            zero, which slicing treated as an offset from the end of the
            sequence, so the value is refused rather than sliced.
        """
        sequence = insert_sequence or ""
        if cdna_end > 0:
            if cdna_start < 1:
                raise ValueError("cDNA start must be at least 1 when the cDNA end is set.")
            return sequence[cdna_start - 1 : cdna_end]
        return ""

    @staticmethod
    def translate_insert_cdna(
        insert_sequence: str,
        cdna_start: int,
        cdna_end: int,
        open_closed: str,
    ) -> ProteinSequence | None:
        """Translate the cDNA portion of an insert and map the coordinates back.

        The insert sequence is sliced between the cDNA start and end
        coordinates and the resulting fragment is translated with the legacy
        open/closed mode. The resolved coordinates are remapped from the
        fragment coordinates into the coordinates of the full insert sequence,
        and the peptide mass of the translated sequence is attached, as in the
        legacy translateInsertCDNA routine.

        :param insert_sequence: DNA sequence of the insert.
        :param cdna_start: one based inclusive start coordinate of the cDNA
            portion within the insert sequence.
        :param cdna_end: one based inclusive end coordinate of the cDNA
            portion within the insert sequence.
        :param open_closed: legacy open/closed mode string, as in the legacy
            translateInsertCDNA routine.
        :return: ProteinSequence carrying the translated cDNA with the
            coordinates mapped into the insert sequence, or None when the mode
            resolves no open reading frame.
        """
        cdna_sequence = SequenceService.find_insert_cdna(insert_sequence, cdna_start, cdna_end)
        new_protein_sequence = SequenceService.translate_all(cdna_sequence, open_closed)
        if not new_protein_sequence:
            # No frame resolved an open reading frame, so there is nothing to
            # translate.
            return None

        new_start = cdna_start + new_protein_sequence.get_seq_start() - 1
        new_end = new_start + len(new_protein_sequence.get_sequence()) * 3 - 1
        new_protein_sequence.set_seq_start(new_start)
        new_protein_sequence.set_seq_end(new_end)

        peptide_mass = SequenceService.calculate_peptide_mass(new_protein_sequence.get_sequence())
        new_protein_sequence.set_peptide_mass(peptide_mass)

        return new_protein_sequence

    @staticmethod
    def find_vector_ors(sequence: str, frame: int) -> list:
        """Return ORFs in one frame, following the legacy findVectorORFs rules.

        An ORF is a translation unit that begins at the first ATG in a protein
        chunk longer than 100 characters, includes the stop codon, and is itself
        longer than 100 characters. A chunk at the 3' end of the sequence that
        has no stop codon is not an ORF and is not reported. The start
        coordinate is taken from the chunk position, not from a search of the
        protein, so repeated sequences keep their own coordinates.

        :param sequence: DNA sequence.
        :param frame: one based frame to scan.
        :return: list of ProteinSequence for qualifying ORFs, empty when none
            qualify. Each entry carries the ORF sequence, the frame, the DNA
            start and end coordinates, and the peptide mass.
        """
        protein = ""
        start = frame - 1
        seq = (sequence or "").upper()
        seq_len = len(seq)
        results = []

        while start < seq_len:
            residue = _codon_residue(seq[start : start + 3])
            if residue is None:
                break
            protein += residue
            start += 3

        chunks = protein.split("*")
        chunk_start = 0
        for index, chunk in enumerate(chunks):
            if index == len(chunks) - 1:
                break
            if len(chunk) > 100:
                met_start = chunk.find("M")
                if met_start >= 0:
                    orf = chunk[met_start:] + "*"
                    if len(orf) > 100:
                        # The chunk index counts amino acids, three nucleotides each, and the
                        # frame adds the offset of the first codon from the first base.
                        seq_start = (chunk_start + met_start) * 3 + frame
                        seq_end = seq_start + len(orf) * 3 - 1
                        peptide_mass = SequenceService.calculate_peptide_mass(orf)
                        results.append(ProteinSequence(orf, frame, seq_start, seq_end, peptide_mass))
            chunk_start += len(chunk) + 1

        return results

    @staticmethod
    def find_vector_frames(sequence: str) -> list:
        """Return the open reading frames of a vector in both orientations.

        The forward orientation runs translation frames one to three over the
        sequence and the reverse orientation runs the same frames over the
        reverse complement, as the legacy getAllFrames routine did. Reverse
        oriented frames carry the orientation "reverse" and the legacy start
        and stop coordinate swap, which maps the reverse complement coordinates
        back onto the original sequence coordinates.

        :param sequence: DNA sequence of the vector.
        :return: list of ProteinSequence for qualifying ORFs, empty when the
            sequence holds no ORF of at least the legacy threshold.
        """
        results = []

        for frame in (1, 2, 3):
            for orf in SequenceService.find_vector_ors(sequence, frame):
                results.append(
                    ProteinSequence(
                        orf.get_sequence(),
                        frame,
                        orf.get_seq_start(),
                        orf.get_seq_end(),
                        orf.get_peptide_mass(),
                        features=orf.features,
                        orientation="forward",
                    )
                )

        reverse_complement = SequenceService.reverse_complement(sequence)
        for frame in (1, 2, 3):
            for orf in SequenceService.find_vector_ors(reverse_complement, frame):
                rev_start = len(reverse_complement) - orf.get_seq_end() + 1
                rev_end = rev_start + len(orf.get_sequence()) * 3 - 1
                results.append(
                    ProteinSequence(
                        orf.get_sequence(),
                        frame,
                        rev_end,
                        rev_start,
                        orf.get_peptide_mass(),
                        features=orf.features,
                        orientation="reverse",
                    )
                )

        return results

    @staticmethod
    def find_vector_frames_report(
        vector_id: str,
        sequence: str,
        features: list[SequenceFeature] | None = None,
    ) -> str:
        """Return the open reading frame report of a vector.

        The legacy getAllFrames routine wrote the report for a vector: a
        heading, then each forward frame and each reverse frame in turn, and
        for every ORF of at least 100 residues its ORF number, start and stop
        positions, length, molecular weight, sequence, and the features that
        overlap it. Reverse frames carry the swapped start and stop coordinates
        of the reverse orientation, as in the legacy report.

        Overlap uses the interval test on the normalized coordinates of the
        ORF and the feature. ORF numbers count from one across both
        orientations, as the legacy routine did.

        :param vector_id: identifier of the vector, used in the heading.
        :param sequence: DNA sequence of the vector.
        :param features: features of the vector that an ORF may overlap.
        :return: the text of the report.
        """
        frames = SequenceService.find_vector_frames(sequence)
        feature_list = features or []
        content = "\nOpen Reading Frames for " + vector_id + "\n"
        content += "======================================================\n\n"
        orf_no = 1

        for orientation, heading in (("forward", "5'3'"), ("reverse", "3'5'")):
            by_frame: dict[int, list[ProteinSequence]] = {}
            for orf in frames:
                if orf.get_orientation() == orientation:
                    by_frame.setdefault(orf.get_frame(), []).append(orf)

            for frame_number in sorted(by_frame):
                if frame_number != 1:
                    content += "\n"
                content += "******************************************************\n"
                content += heading + " frame " + str(frame_number) + "\n"
                content += "******************************************************\n"

                for orf in by_frame[frame_number]:
                    if len(orf.get_sequence()) >= 100:
                        content += SequenceService._orf_report_block(orf_no, orf, feature_list)
                    orf_no += 1

            if orientation == "forward":
                content += "\n"

        return content

    @staticmethod
    def _orf_report_block(orf_no: int, orf: ProteinSequence, feature_list: list[SequenceFeature]) -> str:
        """Return the report block of one ORF, as the legacy frame reports wrote it.

        :param orf_no: number printed in the heading of the block.
        :param orf: the ORF to describe.
        :param feature_list: vector features that an ORF may overlap.
        :return: the text block, ending with a blank line.
        """
        orf_seq = orf.get_sequence()
        orf_low, orf_high = sorted((orf.get_seq_start(), orf.get_seq_end()))
        block = "\nORF no. " + str(orf_no) + "\n======================\n"
        block += "Start position = " + str(orf.get_seq_start()) + "\n"
        block += "Stop position = " + str(orf.get_seq_end()) + "\n"
        block += "Length: " + str(len(orf_seq)) + " aa\n"
        block += "Molecular Weight: " + _legacy_float_text(orf.get_peptide_mass()) + " kDa\n\n"
        block += orf_seq
        block += "\n\nOverlapping features:\n---------------------\n"
        for feature in feature_list:
            feature_low, feature_high = sorted((feature.get_feature_start(), feature.get_feature_end()))
            if feature_low <= orf_high and feature_high >= orf_low:
                label = _feature_overlap_label(feature.get_feature_type(), feature.get_feature_name())
                block += label + ": " + str(feature.get_feature_start()) + "-" + str(feature.get_feature_end()) + "\n"
        block += "\n"
        return block

    @staticmethod
    def find_splice_pairs(features: list[SequenceFeature] | None = None) -> list[tuple[int, int]]:
        """Return the donor and acceptor pairs that define a splicing event.

        Each splice donor, a miscellaneous feature named "splice donor", is
        paired with the splice acceptor, named "splice acceptor", that starts
        after it and is closest to it. The pair is returned as the donor start
        and the acceptor end, both one based and inclusive, so the interval
        between them is the removed portion, as in the legacy routine.

        The legacy code kept the closest acceptor from the previous donor when
        a donor had no acceptor after it, so the donor was paired with the
        wrong acceptor. Each donor is paired on its own here, and a donor with
        no acceptor after it yields no pair. A pair whose acceptor end lies
        before the donor start is not a valid removal and is skipped.

        :param features: vector features, including the splice donor and
            acceptor features.
        :return: list of (donor start, acceptor end) pairs in donor order.
        """
        feature_list = features or []

        def is_splice(feature: SequenceFeature, label: str) -> bool:
            """Return True when a miscellaneous feature carries the given splice label."""
            return feature.get_feature_type().lower() == "miscellaneous" and feature.get_feature_name().lower() == label

        donors = sorted((f.get_feature_start(), f.get_feature_end()) for f in feature_list if is_splice(f, "splice donor"))
        acceptors = sorted((f.get_feature_start(), f.get_feature_end()) for f in feature_list if is_splice(f, "splice acceptor"))

        pairs = []
        for donor_start, _donor_end in donors:
            closest_end = None
            closest_diff = None
            for acceptor_start, acceptor_end in acceptors:
                if acceptor_start > donor_start:
                    diff = acceptor_start - donor_start
                    if closest_diff is None or diff < closest_diff:
                        closest_diff = diff
                        closest_end = acceptor_end
            if closest_end is not None and closest_end >= donor_start:
                pairs.append((donor_start, closest_end))
        return pairs

    @staticmethod
    def _map_splice_position(position: int, donor_start: int, removed: int) -> int:
        """Map a position in the fused sequence back onto the original vector.

        Positions before the removed interval are unchanged. Positions at or
        after the donor start are shifted by the length of the removed interval.

        :param position: one based position in the fused sequence.
        :param donor_start: one based donor start of the removed interval.
        :param removed: length of the removed interval.
        :return: the one based position in the original vector.
        """
        return position if position < donor_start else position + removed

    @staticmethod
    def find_splice_orfs(sequence: str, features: list[SequenceFeature] | None = None) -> list[ProteinSequence]:
        """Return the ORFs produced by each splicing event, in original coordinates.

        For each donor and acceptor pair the interval between them is removed,
        giving the fused sequence. The fused sequence is translated in three
        forward frames and its reverse complement is translated in three
        reverse frames. The coordinates of each ORF are mapped back onto the
        original vector, by re-inserting the removed interval, so both ends of
        an ORF are placed correctly, not only its end.

        Reverse ORFs use the rule of the reverse frame report: the fused
        reverse complement positions are converted with length minus end plus
        one, then mapped back, and the start and stop are reported swapped.
        Identical ORFs produced by different pairs are reported once.

        :param sequence: DNA sequence of the vector.
        :param features: vector features, including the splice donor and
            acceptor features.
        :return: list of ProteinSequence, each with the mapped coordinates and
            its orientation.
        """
        seq = "".join((sequence or "").split()).upper()
        results = []
        seen = set()

        for donor_start, acceptor_end in SequenceService.find_splice_pairs(features):
            removed = acceptor_end - donor_start + 1
            fused = seq[: donor_start - 1] + seq[acceptor_end:]

            for frame in (1, 2, 3):
                for orf in SequenceService.find_vector_ors(fused, frame):
                    start = SequenceService._map_splice_position(orf.get_seq_start(), donor_start, removed)
                    end = SequenceService._map_splice_position(orf.get_seq_end(), donor_start, removed)
                    key = ("forward", frame, start, end)
                    if key not in seen:
                        seen.add(key)
                        results.append(ProteinSequence(orf.get_sequence(), frame, start, end, orf.get_peptide_mass(), orientation="forward"))

            reverse_fused = SequenceService.reverse_complement(fused).upper()
            fused_length = len(fused)
            for frame in (1, 2, 3):
                for orf in SequenceService.find_vector_ors(reverse_fused, frame):
                    low = fused_length - orf.get_seq_end() + 1
                    high = fused_length - orf.get_seq_start() + 1
                    low_original = SequenceService._map_splice_position(low, donor_start, removed)
                    high_original = SequenceService._map_splice_position(high, donor_start, removed)
                    key = ("reverse", frame, high_original, low_original)
                    if key not in seen:
                        seen.add(key)
                        results.append(ProteinSequence(orf.get_sequence(), frame, high_original, low_original, orf.get_peptide_mass(), orientation="reverse"))

        return results

    @staticmethod
    def find_splice_orf_report(
        vector_id: str,
        sequence: str,
        features: list[SequenceFeature] | None = None,
        first_orf_no: int = 1,
    ) -> str:
        """Return the report of ORFs produced by splicing events.

        The legacy getSpliceORFs routine wrote a heading, then the forward and
        reverse frames that contain ORFs of at least 100 residues, which were
        not already in the ordinary frame report. The ORF numbers continued from
        the ordinary report, so the first number is passed in.

        Each frame section is headed once, where the legacy code repeated the
        heading for every ORF in the frame.

        :param vector_id: identifier of the vector; unused in the heading, kept
            so the report signature matches the ordinary frame report.
        :param sequence: DNA sequence of the vector.
        :param features: vector features, including the splice donor and
            acceptor features.
        :param first_orf_no: number of the first ORF in this report.
        :return: the text of the report, empty of ORFs when none are new.
        """
        spliced = SequenceService.find_splice_orfs(sequence, features)
        ordinary = {orf.get_sequence() for orf in SequenceService.find_vector_frames(sequence)}
        feature_list = features or []

        content = "===============================================================\n"
        content += "ORFs generated from potential splicing events:\n"
        content += "===============================================================\n\n"
        orf_no = first_orf_no

        for orientation, heading in (("forward", "5'3'"), ("reverse", "3'5'")):
            by_frame: dict[int, list[ProteinSequence]] = {}
            for orf in spliced:
                if orf.get_orientation() == orientation and len(orf.get_sequence()) >= 100 and orf.get_sequence() not in ordinary:
                    by_frame.setdefault(orf.get_frame(), []).append(orf)

            for frame_number in sorted(by_frame):
                if frame_number != 1:
                    content += "\n"
                content += "******************************************************\n"
                content += heading + " frame " + str(frame_number) + "\n"
                content += "******************************************************\n"
                for orf in by_frame[frame_number]:
                    content += SequenceService._orf_report_block(orf_no, orf, feature_list)
                    orf_no += 1

        return content

    # ------------------------------------------------------------------
    # Vector sequence assembly
    # ------------------------------------------------------------------

    @staticmethod
    def linker_from_oligo(insert_sequence: str, primer_sequence: str, linker: str = "") -> str:
        """Return the linker sequence that precedes an insert on a primer.

        The legacy routine walked the trailing portion of a primer sequence
        after a cloning site and collected the leading bases of the primer
        until the remaining primer sequence matched the start of the insert
        sequence, which is the portion between the primer and the insert.

        :param insert_sequence: DNA sequence of the insert.
        :param primer_sequence: trailing portion of the primer sequence after
            the cloning site.
        :param linker: accumulated linker sequence, used while recursing.
        :return: the linker sequence that precedes the insert, as in the
            legacy routine. An empty string means the insert starts at the
            primer sequence itself.
        """
        if (insert_sequence or "").find(primer_sequence) != 0:
            return SequenceService.linker_from_oligo(insert_sequence, primer_sequence[1:], linker + primer_sequence[0])
        return linker

    @staticmethod
    def _overhang_at_cut(enzyme, sequence: str, cut_index: int) -> str:
        """Return the overhang bases that an enzyme leaves at a cut.

        A 5' overhang starts at the cut and reads forward. A 3' overhang ends at
        the cut and reads back, as in the legacy overhang checks. The length is
        the enzyme's overhang length, which is the same for every site the
        enzyme matches.

        :param enzyme: Biopython enzyme object.
        :param sequence: upper case molecule the cut lies on.
        :param cut_index: zero based index of the first base after the cut.
        :return: the overhang bases found in the sequence, upper case.
        """
        length = len(enzyme.ovhgseq)
        if enzyme.is_5overhang():
            return sequence[cut_index : cut_index + length]
        return sequence[cut_index - length : cut_index]

    @staticmethod
    def construct_non_recombinant_vector(
        parent_vector: str,
        insert: str,
        five_prime_enzyme: str,
        three_prime_enzyme: str,
        reverse_insert: bool = False,
    ) -> str:
        """Assemble a non-recombinant vector from a parent vector and an insert.

        The legacy constructNonRecombSequence routine replaced the region of the
        parent vector between its cloning sites with the region of the insert
        between the same two enzymes' sites. The parent is cut at its first 5'
        site and its last 3' site, the insert at its first 5' site and last 3'
        site. The vector is the parent up to its 5' cut, the insert region, and
        the parent from its 3' cut.

        When the two enzymes are the same, the search on both molecules is linear
        and the 5' cut is the first site and the 3' cut is the last site. When
        they differ, both molecules are circular. The legacy code made the same
        choice, and the comment there explains why linear searches must not be
        used for identical sites on the insert.

        The case of the insert region is kept from the insert, as the legacy
        code did. The parent is returned in upper case.

        For degenerate cloning sites the overhangs at the cuts are compared base
        for base, because the enzyme's pattern does not fix them. Hybrid sites
        are built by construct_hybrid_vector.

        Two failures return an empty string in the legacy code: no 3' site on the
        parent, and a 3' cut at the first base. Both now raise, and a 3' cut at
        the first base is valid.

        :param parent_vector: DNA sequence of the parent vector.
        :param insert: DNA sequence of the insert.
        :param five_prime_enzyme: enzyme name of the 5' cloning site.
        :param three_prime_enzyme: enzyme name of the 3' cloning site.
        :param reverse_insert: True to reverse complement the insert first.
        :return: the assembled vector sequence.
        :failure: raises VectorConstructionError when a sequence is empty, a site
            is unknown or absent from either molecule, the 5' cut lies after the
            3' cut on the parent or on the insert, or, for degenerate sites, the
            overhangs at the cuts differ.
        """
        if not five_prime_enzyme or not three_prime_enzyme:
            raise VectorConstructionError("Both cloning site enzymes are required.")

        parent = "".join((parent_vector or "").split()).upper()
        insert_seq = "".join((insert or "").split())
        if not parent:
            raise VectorConstructionError("Empty parent vector sequence.")
        if not insert_seq:
            raise VectorConstructionError("Empty insert sequence.")

        five_enzyme = _cloning_enzyme(five_prime_enzyme)
        three_enzyme = _cloning_enzyme(three_prime_enzyme)
        degenerate = five_enzyme.is_ambiguous() or three_enzyme.is_ambiguous()

        linear = five_prime_enzyme == three_prime_enzyme

        if reverse_insert:
            insert_seq = SequenceService.reverse_complement(insert_seq)

        parent_bio = Seq(parent)
        insert_bio = Seq(insert_seq.upper())

        parent_five = sorted(five_enzyme.search(parent_bio, linear))
        if not parent_five:
            raise VectorConstructionError("5' cloning site not found on the parent vector.")
        parent_three = sorted(three_enzyme.search(parent_bio, linear))
        if not parent_three:
            raise VectorConstructionError("3' cloning site not found on the parent vector.")

        parent_five_cut = parent_five[0] - 1
        parent_three_cut = parent_three[-1] - 1
        if parent_five_cut > parent_three_cut:
            raise VectorConstructionError("5' site occurs after 3' site on the parent vector.")

        insert_five = sorted(five_enzyme.search(insert_bio, linear))
        insert_three = sorted(three_enzyme.search(insert_bio, linear))
        if not insert_five or not insert_three:
            raise VectorConstructionError("Cloning sites not found in the insert.")

        insert_five_cut = insert_five[0] - 1
        insert_three_first_cut = insert_three[0] - 1
        insert_three_last_cut = insert_three[-1] - 1
        if insert_five_cut > insert_three_first_cut:
            raise VectorConstructionError("5' site occurs after 3' site on the insert.")

        if degenerate:
            # A degenerate site matches several sequences, so two sites can
            # match the pattern and still carry different overhangs. The bases
            # at the cut are compared, not the enzyme's overhang pattern.
            parent_five_overhang = SequenceService._overhang_at_cut(five_enzyme, parent, parent_five_cut)
            insert_five_overhang = SequenceService._overhang_at_cut(five_enzyme, insert_seq.upper(), insert_five_cut)
            if parent_five_overhang != insert_five_overhang:
                raise VectorConstructionError("Incompatible 5' overhangs")
            parent_three_overhang = SequenceService._overhang_at_cut(three_enzyme, parent, parent_three_cut)
            insert_three_overhang = SequenceService._overhang_at_cut(three_enzyme, insert_seq.upper(), insert_three_last_cut)
            if parent_three_overhang != insert_three_overhang:
                raise VectorConstructionError("Incompatible 3' overhangs")

        insert_region = insert_seq[insert_five_cut:insert_three_last_cut]
        return parent[:parent_five_cut] + insert_region + parent[parent_three_cut:]

    @staticmethod
    def _elucidate_parts(enzyme) -> tuple[str, str, str]:
        """Split an enzyme's elucidated site into flank, overhang, and flank.

        Biopython marks the two cut positions with "^" and "_". The overhang is
        the text between them. The left flank is the text before the first mark
        and the right flank the text after the second, whichever strand is cut
        first.

        :param enzyme: Biopython enzyme object.
        :return: (left flank, overhang, right flank) of the top strand.
        """
        marked = enzyme.elucidate()
        marks = [index for index, char in enumerate(marked) if char in "^_"]
        first, second = marks[0], marks[1]
        return marked[:first], marked[first + 1 : second], marked[second + 1 :]

    @staticmethod
    def _hybrid_junction(left_enzyme: str, right_enzyme: str) -> str:
        """Return the hybrid junction sequence made from two compatible enzymes.

        The junction is the left enzyme's flank, the shared overhang, and the
        right enzyme's flank, read on the top strand. Biopython marks the cut
        positions in the elucidated site with "^" and "_", and the overhang lies
        between the two marks whichever way the enzyme cuts. The flanks are the
        text before the first mark and after the second, so the junction is
        found without assuming that the flanks have equal length.

        :param left_enzyme: enzyme whose flank lies on the upstream side.
        :param right_enzyme: enzyme whose flank lies on the downstream side.
        :return: the hybrid junction sequence, upper case.
        :failure: raises VectorConstructionError when either enzyme is
            degenerate, because its pattern does not fix the overhang, or when
            the two enzymes do not share an overhang or are not compatible ends.
        """
        left = _cloning_enzyme(left_enzyme)
        right = _cloning_enzyme(right_enzyme)
        if left.is_ambiguous() or right.is_ambiguous():
            raise VectorConstructionError(
                "Degenerate sites need the junction built from the bases at the cut; use _junction_from_molecules."
            )
        if right not in left.compatible_end() or left.ovhgseq != right.ovhgseq:
            raise VectorConstructionError(
                "Cloning sites " + left_enzyme + " and " + right_enzyme + " cannot be hybridized."
            )
        left_flank, overhang, _ = SequenceService._elucidate_parts(left)
        _, _, right_flank = SequenceService._elucidate_parts(right)
        return (left_flank + overhang + right_flank).upper()

    @staticmethod
    def _site_start(enzyme, sequence: str) -> int | None:
        """Return the zero based start of the first site an enzyme matches.

        Biopython reports the first base after the top strand cut, the "^"
        mark. The site starts that many site bases before the cut, not counting
        the "_" mark of a 3' overhang. This works for degenerate enzymes, whose
        sites a literal search cannot find.

        :param enzyme: Biopython enzyme object.
        :param sequence: upper case molecule to search, treated as linear.
        :return: zero based site start, or None when the enzyme does not match.
        """
        positions = sorted(enzyme.search(Seq(sequence), linear=True))
        if not positions:
            return None
        marked = enzyme.elucidate()
        caret = marked.index("^")
        # The "_" mark of a 3' overhang lies before the cut but is not a base of
        # the site, so it is not counted.
        bases_before_cut = caret - marked[:caret].count("_")
        return positions[0] - 1 - bases_before_cut

    @staticmethod
    def _site_parts(enzyme) -> tuple[int, int, int]:
        """Return the left flank, overhang, and right flank lengths of a site, in bases."""
        marked = enzyme.elucidate()
        marks = [index for index, char in enumerate(marked) if char in "^_"]
        first, second = marks[0], marks[1]
        return first, second - first - 1, len(marked) - second - 1

    @staticmethod
    def _junction_from_molecules(
        left_enzyme,
        left_sequence: str,
        left_start: int,
        right_enzyme,
        right_sequence: str,
        right_start: int,
    ) -> str:
        """Return a hybrid junction built from the bases actually present at two sites.

        The left flank comes from the left molecule's site. The overhang and the
        right flank come from the right molecule's site, as the legacy
        getHybridDegenerate routine took them. Reading the bases, rather than the
        enzyme pattern, is what makes this correct for degenerate sites. The two
        overhangs must match base for base.

        :param left_enzyme: enzyme whose site lies on the left molecule.
        :param left_sequence: upper case left molecule.
        :param left_start: zero based start of the left site.
        :param right_enzyme: enzyme whose site lies on the right molecule.
        :param right_sequence: upper case right molecule.
        :param right_start: zero based start of the right site.
        :return: the junction sequence, upper case.
        :failure: raises VectorConstructionError when the overhangs differ.
        """
        left_flank_len, left_overhang_len, _ = SequenceService._site_parts(left_enzyme)
        right_flank_len, right_overhang_len, right_tail_len = SequenceService._site_parts(right_enzyme)

        left_flank = left_sequence[left_start : left_start + left_flank_len]
        left_overhang = left_sequence[left_start + left_flank_len : left_start + left_flank_len + left_overhang_len]
        right_overhang_start = right_start + right_flank_len
        right_overhang = right_sequence[right_overhang_start : right_overhang_start + right_overhang_len]
        right_tail_start = right_overhang_start + right_overhang_len
        right_tail = right_sequence[right_tail_start : right_tail_start + right_tail_len]

        if left_overhang != right_overhang:
            raise VectorConstructionError("Incompatible hybrid overhangs.")
        return (left_flank + right_overhang + right_tail).upper()

    @staticmethod
    def construct_hybrid_vector(
        parent_vector: str,
        insert: str,
        five_prime_site,
        three_prime_site,
        five_prime_linker: str = "",
        three_prime_linker: str = "",
    ) -> str:
        """Assemble a vector from a parent and an insert joined by hybrid sites.

        A hybrid site is a pair of enzymes whose overhangs match, written as a
        tuple (vector side, insert side) for the 5' site, and (insert side,
        vector side) for the 3' site. A plain site is a single enzyme name, which
        must be used as it is on the vector. The legacy hybrid routine handled
        the three combinations, and they are handled here in the same way:

        - 5' hybrid with a plain 3' site: the vector's 5' site is replaced by the
          5' junction and the 3' site is kept.
        - 5' and 3' hybrid: both vector sites are replaced by their junctions.
        - plain 5' site with 3' hybrid: the 3' site is replaced by its junction
          and the 5' site is kept.

        For unambiguous enzymes the junction follows from the enzyme pattern, by
        _hybrid_junction. For degenerate enzymes the pattern does not fix the
        overhang, so the junction is built from the bases actually present at the
        sites, by _junction_from_molecules, and the partner site must be in the
        insert.

        Linkers are optional. They are placed at the junctions, between the
        junction and the insert, as the legacy routine did. Empty linkers give
        the junctions directly against the insert.

        Two legacy defects are not carried over. In the two-hybrid case the 3'
        site was copied as well as replaced, so the 3' site appeared twice. The
        legacy checks for a site at position 0 also rejected valid sites, which
        now pass.

        The insert region is returned in lower case, as in the legacy routine
        for the 5' hybrid case. The parent is returned in upper case.

        The legacy fallback that searches for the hybrid 5' sequence in the
        parent is not ported, because it works around one backbone and needs a
        decision before it is generalized.

        :param parent_vector: DNA sequence of the parent vector.
        :param insert: DNA sequence of the insert.
        :param five_prime_site: plain enzyme name, or a (vector, insert) tuple.
        :param three_prime_site: plain enzyme name, or an (insert, vector) tuple.
        :param five_prime_linker: sequence placed between the 5' junction and
            the insert; empty for none.
        :param three_prime_linker: sequence placed between the insert and the 3'
            junction; empty for none.
        :return: the assembled vector sequence.
        :failure: raises VectorConstructionError when the sites cannot be placed
            or hybridized, when the 5' site lies after the 3' site, or when neither
            end is a hybrid.
        """
        parent = "".join((parent_vector or "").split()).upper()
        insert_upper = "".join((insert or "").split()).upper()
        if not parent:
            raise VectorConstructionError("Empty parent vector sequence.")
        if not insert_upper:
            raise VectorConstructionError("Empty insert sequence.")

        five_hybrid = isinstance(five_prime_site, tuple)
        three_hybrid = isinstance(three_prime_site, tuple)
        if not five_hybrid and not three_hybrid:
            raise VectorConstructionError("A hybrid site is required at one or both ends.")

        five_vector = five_prime_site[0] if five_hybrid else five_prime_site
        three_vector = three_prime_site[1] if three_hybrid else three_prime_site
        five_enzyme = _cloning_enzyme(five_vector)
        three_enzyme = _cloning_enzyme(three_vector)

        five_start = SequenceService._site_start(five_enzyme, parent)
        three_start = SequenceService._site_start(three_enzyme, parent)
        if five_start is None or three_start is None:
            raise VectorConstructionError("Cloning sites not found on the parent vector.")
        if five_start > three_start:
            raise VectorConstructionError("5' site occurs after 3' site on the parent vector.")

        if five_hybrid:
            insert_enzyme = _cloning_enzyme(five_prime_site[1])
            if five_enzyme.is_ambiguous() or insert_enzyme.is_ambiguous():
                insert_start = SequenceService._site_start(insert_enzyme, insert_upper)
                if insert_start is None:
                    raise VectorConstructionError("5' hybrid partner not found in the insert.")
                five_junction = SequenceService._junction_from_molecules(
                    five_enzyme, parent, five_start, insert_enzyme, insert_upper, insert_start,
                )
            else:
                five_junction = SequenceService._hybrid_junction(five_prime_site[0], five_prime_site[1])
        else:
            five_junction = parent[five_start : five_start + len(five_enzyme.site)]

        pre_sequence = parent[:five_start]
        if three_hybrid:
            insert_enzyme = _cloning_enzyme(three_prime_site[0])
            if insert_enzyme.is_ambiguous() or three_enzyme.is_ambiguous():
                insert_start = SequenceService._site_start(insert_enzyme, insert_upper)
                if insert_start is None:
                    raise VectorConstructionError("3' hybrid partner not found in the insert.")
                three_junction = SequenceService._junction_from_molecules(
                    insert_enzyme, insert_upper, insert_start, three_enzyme, parent, three_start,
                )
            else:
                three_junction = SequenceService._hybrid_junction(three_prime_site[0], three_prime_site[1])
            tail = three_junction + parent[three_start + len(three_enzyme.site) :]
        else:
            tail = parent[three_start:]

        return (
            pre_sequence
            + five_junction
            + (five_prime_linker or "")
            + insert_upper.lower()
            + (three_prime_linker or "")
            + tail
        )

    @staticmethod
    def _single_occurrence(sequence: str, site: str, name: str) -> int:
        """Return the start of the one occurrence of a site, or raise.

        :param sequence: upper case molecule to search.
        :param site: upper case site sequence.
        :param name: site name for the error message.
        :return: zero based start of the site.
        :failure: raises VectorConstructionError when the site is absent, and
            when it occurs more than once.
        """
        count = sequence.count(site)
        if count == 0:
            raise VectorConstructionError(name + " site not found on the parent vector.")
        if count > 1:
            raise VectorConstructionError(name + " site found more than once on the parent vector.")
        return sequence.find(site)

    @staticmethod
    def construct_entry_vector(parent_vector: str, insert: str) -> str:
        """Assemble a Gateway entry clone from an attP parent vector and an insert.

        The legacy entryVectorSequence routine trimmed the insert to run from its
        attB1 boundary to the end of its attB2 boundary, then replaced the parent
        region between the attP1 and attP2 sites with that trimmed insert. The
        parent keeps the attP1 core before the insert and the attP2 core after
        it, so the result carries the attL1 and attL2 junctions.

        Both attP sites must occur exactly once on the parent. The insert must
        contain both attB boundaries. The 5' site must lie before the 3' site.

        The insert region keeps the case of the insert, as the legacy routine
        did. The parent is returned in upper case.

        Legacy defects not carried over. The attP2 check tested the position for
        truth, so a site at position zero was refused. The site search on the
        parent was case sensitive while the count was not, so a lower case
        parent gave wrong positions. The replacement used str.replace, which
        replaces every copy of the removed region. A missing insert boundary
        produced a silently wrong slice.

        :param parent_vector: DNA sequence of the attP parent vector.
        :param insert: DNA sequence of the insert, with attB boundaries.
        :return: the entry clone sequence.
        :failure: raises VectorConstructionError when a sequence is empty, a site
            is absent or occurs more than once, an insert boundary is missing, or
            the attP1 site lies after the attP2 site.
        """
        parent = "".join((parent_vector or "").split()).upper()
        if not parent:
            raise VectorConstructionError("Empty parent vector sequence.")
        if not insert or not "".join(insert.split()):
            raise VectorConstructionError("Empty insert sequence.")
        insert_seq = "".join(insert.split())

        insert_lower = insert_seq.lower()
        boundary_start = insert_lower.find(_GATEWAY_ATTB1_START)
        boundary_end = insert_lower.rfind(_GATEWAY_ATTB2_END.lower())
        if boundary_start < 0 or boundary_end < 0:
            raise VectorConstructionError("attB boundaries not found on the insert.")
        trimmed_insert = insert_seq[boundary_start : boundary_end + len(_GATEWAY_ATTB2_END)]

        attp1 = _GATEWAY_ATTP1_START + _GATEWAY_ATTP1_END
        attp2 = _GATEWAY_ATTP2_START + _GATEWAY_ATTP2_MIDDLE + _GATEWAY_ATTP2_END
        attp1_start = SequenceService._single_occurrence(parent, attp1, "attP1")
        attp2_start = SequenceService._single_occurrence(parent, attp2, "attP2")

        replace_start = attp1_start + len(_GATEWAY_ATTP1_START)
        replace_end = attp2_start + len(_GATEWAY_ATTP2_START) + len(_GATEWAY_ATTP2_MIDDLE)
        if replace_start > replace_end:
            raise VectorConstructionError("attP1 occurs after attP2 on the parent vector.")

        return parent[:replace_start] + trimmed_insert + parent[replace_end:]

    @staticmethod
    def construct_expression_vector(destination_vector: str, entry_clone: str) -> str:
        """Assemble a Gateway expression clone from an attR destination and an entry clone.

        The legacy expressionVectorSequence routine trimmed the entry clone to run
        from its attL1 boundary to its attL2 boundary, then replaced the
        destination region between the attR1 and attR2 sites with that trimmed
        clone. The destination keeps the three bases of attR1 before the clone,
        so the result carries the attB1 and attB2 junctions.

        Both attR core sites must occur exactly once on the destination. The
        entry clone must contain both attL boundaries, and the attL1 boundary
        must lie before the attL2 boundary.

        The clone region is returned in lower case, as in the legacy routine. The
        destination is returned in upper case.

        Legacy defects not carried over. A reversed attR order printed a message
        and returned an empty string, which the caller could not tell from a
        real result, so it now raises. The replacement used str.replace, which
        replaces every copy of the removed region.

        :param destination_vector: DNA sequence of the attR destination vector.
        :param entry_clone: DNA sequence of the entry clone, with attL boundaries.
        :return: the expression clone sequence.
        :failure: raises VectorConstructionError when a sequence is empty, an
            attR site is absent or occurs more than once, an attL boundary is
            missing, or the attR1 site lies after the attR2 site.
        """
        destination = "".join((destination_vector or "").split()).upper()
        if not destination:
            raise VectorConstructionError("Empty destination vector sequence.")
        clone = "".join((entry_clone or "").split()).upper()
        if not clone:
            raise VectorConstructionError("Empty entry clone sequence.")

        attl1_start = clone.find(_GATEWAY_ATTP1_END)
        attl2_end = clone.find(_GATEWAY_ATTB2_END)
        if attl1_start < 0 or attl2_end < 0 or attl2_end < attl1_start:
            raise VectorConstructionError("attL boundaries not found on the entry clone.")
        clone_region = "".join((entry_clone or "").split())[attl1_start : attl2_end + len(_GATEWAY_ATTB2_END)]

        attr1_start = SequenceService._single_occurrence(destination, _GATEWAY_ATTR1_CORE, "attR1")
        attr2_start = SequenceService._single_occurrence(destination, _GATEWAY_ATTR2_CORE, "attR2")

        replace_start = attr1_start + 3
        replace_end = attr2_start + len(_GATEWAY_ATTR2_CORE)
        if replace_start > replace_end:
            raise VectorConstructionError("attR1 occurs after attR2 on the destination vector.")

        return destination[:replace_start] + clone_region.lower() + destination[replace_end:]

    @staticmethod
    def vector_map_arc(start: int, end: int, sequence_length: int) -> tuple[float, float]:
        """Return the start angle and extent, in degrees, of a feature arc on the vector map.

        The map starts at the top of the circle, at 90 degrees, and runs
        clockwise, so the start angle falls as the sequence advances. Each base
        occupies one unit angle, 360 divided by the sequence length. Base
        position p occupies the span from (p - 1) units to p units, so a feature
        covers exactly its bases from its start to its end, inclusive.

        The legacy routine measured the span from the start position to the end
        position, which left the first base outside the arc and shifted every
        arc by one base. That is not carried over.

        :param start: one based inclusive first base of the feature.
        :param end: one based inclusive last base of the feature, not before start.
        :param sequence_length: length of the vector in bases.
        :return: (start angle, extent) in degrees, as ReportLab's arc takes them.
            The extent is negative because the arc runs clockwise.
        :failure: raises ValueError when the length is not positive, or when the
            coordinates are not 1 <= start <= end <= length. A feature across the
            origin is not supported yet.
        """
        if sequence_length <= 0:
            raise ValueError("Sequence length must be positive.")
        if not (1 <= start <= end <= sequence_length):
            raise ValueError("Feature coordinates must satisfy 1 <= start <= end <= sequence length.")
        unit = 360.0 / sequence_length
        start_angle = 90.0 - (start - 1) * unit
        extent = -(end - start + 1) * unit
        return start_angle, extent

    @staticmethod
    def vector_map_label_point(angle: float) -> tuple[float, float]:
        """Return the point just outside the map circle at an angle, for a feature label.

        :param angle: angle in degrees, measured counter clockwise from the positive x axis.
        :return: (x, y) on the page, 5 units outside the circle.
        """
        radius = _VECTOR_MAP_RADIUS + 5
        radians = math.radians(angle)
        return (
            _VECTOR_MAP_ORIGIN_X + radius * math.cos(radians),
            _VECTOR_MAP_ORIGIN_Y + radius * math.sin(radians),
        )

    @staticmethod
    def draw_vector_map_base(canvas: Canvas, sequence_length: int) -> None:
        """Draw the page size, the circle of the vector, and the position one marker.

        :param canvas: ReportLab canvas the map is drawn onto.
        :param sequence_length: length of the vector in bases, which must be positive.
        :return: None.
        :failure: raises ValueError when the length is not positive.
        """
        if sequence_length <= 0:
            raise ValueError("Sequence length must be positive.")
        origin_x = _VECTOR_MAP_ORIGIN_X
        origin_y = _VECTOR_MAP_ORIGIN_Y
        radius = _VECTOR_MAP_RADIUS

        canvas.setPageSize(_VECTOR_MAP_PAGE_SIZE)
        canvas.setStrokeColorRGB(0, 0, 0)
        canvas.saveState()
        canvas.circle(origin_x, origin_y, radius)
        canvas.restoreState()

        canvas.setLineWidth(1)
        canvas.setStrokeColor(black)
        canvas.setFillColor(black)
        canvas.saveState()
        marker = canvas.beginPath()
        marker.moveTo(origin_x, origin_y + radius + 7)
        marker.lineTo(origin_x - 5, origin_y + radius + 14)
        marker.lineTo(origin_x + 5, origin_y + radius + 14)
        marker.lineTo(origin_x, origin_y + radius + 7)
        canvas.drawPath(marker, True, True)
        text = canvas.beginText()
        text.setStrokeColor(black)
        text.setFillColor(black)
        text.setFont("Helvetica-Bold", 16)
        text.setTextOrigin(origin_x - 5, origin_y + radius + 19)
        text.textOut("1")
        canvas.drawText(text)
        canvas.restoreState()

    @staticmethod
    def draw_vector_map_arcs(
        canvas: Canvas,
        sequence_length: int,
        features: list[SequenceFeature],
        feature_colors: dict[str, object],
    ) -> None:
        """Draw one coloured arc on the vector map for each feature.

        The arcs are drawn with the legacy line width. Each feature's colour is
        looked up by its feature type. A feature whose type has no colour is
        refused, rather than drawn in a default colour that would hide it.

        :param canvas: ReportLab canvas the arcs are drawn onto.
        :param sequence_length: length of the vector in bases.
        :param features: features with one based inclusive coordinates.
        :param feature_colors: mapping of feature type to ReportLab colour.
        :return: None.
        :failure: raises ValueError for an invalid feature span or a feature type
            with no colour.
        """
        for feature in features:
            if feature.get_feature_type() not in feature_colors:
                raise ValueError("No colour is defined for feature type '" + feature.get_feature_type() + "'.")
            start_angle, extent = SequenceService.vector_map_arc(
                feature.get_feature_start(), feature.get_feature_end(), sequence_length,
            )
            colour = feature_colors[feature.get_feature_type()]
            radius = _VECTOR_MAP_RADIUS
            origin_x = _VECTOR_MAP_ORIGIN_X
            origin_y = _VECTOR_MAP_ORIGIN_Y
            path = canvas.beginPath()
            canvas.setLineWidth(_VECTOR_MAP_ARC_WIDTH)
            canvas.setLineJoin(1)
            canvas.setStrokeColor(colour)
            canvas.saveState()
            path.arc(origin_x - radius, origin_y - radius, origin_x + radius, origin_y + radius, start_angle, extent)
            canvas.drawPath(path)
            canvas.restoreState()

    @staticmethod
    def vector_map_feature_text(feature: SequenceFeature) -> str:
        """Return the text of a feature's label on the vector map.

        A cDNA insert is labelled "cDNA Insert", and a promoter keeps its name
        followed by the word "promoter", as in the legacy drawMap routine. The
        cDNA test accepts the taxonomy name, as elsewhere in the port.

        :param feature: the feature to label.
        :return: the label text, without the coordinates.
        """
        name = feature.get_feature_name()
        kind = feature.get_feature_type().lower()
        if _is_cdna_feature(kind):
            return "cDNA Insert"
        if kind == "promoter":
            return name + " promoter"
        return name

    @staticmethod
    def vector_map_leader(feature: SequenceFeature, sequence_length: int) -> dict:
        """Return the leader line and text placement of a long feature's label.

        The label starts just outside the circle at the feature's arc start. The
        side is chosen by the start base: a feature that starts in the first half
        of the sequence is labelled to the right, and the rest to the left. The
        label goes above the centre when its anchor is above the centre line,
        and below otherwise. The text is left aligned on the right and right
        aligned on the left, so it stays clear of the circle.

        The legacy routine computed the leader offsets with math.sin and
        math.cos of 45, which are radians, not degrees. The leader here is 45
        degrees, which is what the offsets were chosen for.

        :param feature: a feature longer than 150 nt.
        :param sequence_length: length of the vector in bases.
        :return: dict with "anchor", "elbow", and "text" (x, y points) and
            "align" ("left" or "right").
        """
        start_angle, _extent = SequenceService.vector_map_arc(
            feature.get_feature_start(), feature.get_feature_end(), sequence_length,
        )
        anchor_x, anchor_y = SequenceService.vector_map_label_point(start_angle)
        right_side = feature.get_feature_start() < sequence_length / 2
        upper = anchor_y > _VECTOR_MAP_ORIGIN_Y
        radians = math.radians(_VECTOR_MAP_LEADER_ANGLE)
        dx = _VECTOR_MAP_LEADER_DX * abs(math.sin(radians))
        dy = _VECTOR_MAP_LEADER_DY * abs(math.cos(radians))
        elbow_x = anchor_x + (dx if right_side else -dx)
        elbow_y = anchor_y + (dy if upper else -dy)
        return {
            "anchor": (anchor_x, anchor_y),
            "elbow": (elbow_x, elbow_y),
            "text": (elbow_x, elbow_y),
            "align": "left" if right_side else "right",
        }

    @staticmethod
    def plan_vector_map_labels(
        sequence_length: int,
        features: list[SequenceFeature],
        feature_colors: dict[str, object],
    ) -> tuple[list[dict], list[dict]]:
        """Split the features into map labels and the lower left list.

        Features are taken in the order of the legacy map, largest first, with
        features of equal size in their input order. A feature longer than 150
        nt gets a label on the map, from vector_map_leader. A shorter feature is
        listed under the heading, one entry per line.

        :param sequence_length: length of the vector in bases.
        :param features: features with one based inclusive coordinates.
        :param feature_colors: mapping of feature type to colour.
        :return: (map labels, list entries). Each map label holds its leader
            placement, its text, and its colour. Each list entry holds its text
            and colour.
        :failure: raises ValueError for a feature type with no colour, or a feature
            span that vector_map_arc refuses.
        """
        sized = [feature for feature in features if feature.get_feature_size() > 0]
        ordered = SequenceService.prepare_oligo_map_features(sized)
        map_labels = []
        list_entries = []
        for feature in ordered:
            if feature.get_feature_type() not in feature_colors:
                raise ValueError("No colour is defined for feature type '" + feature.get_feature_type() + "'.")
            colour = feature_colors[feature.get_feature_type()]
            text = SequenceService.vector_map_feature_text(feature) + " (" + str(feature.get_feature_start()) + "-" + str(feature.get_feature_end()) + ")"
            if feature.get_feature_size() > _VECTOR_MAP_SHORT_FEATURE_NT:
                placement = SequenceService.vector_map_leader(feature, sequence_length)
                map_labels.append({"placement": placement, "text": text, "colour": colour})
            else:
                list_entries.append({"text": text, "colour": colour})
        return map_labels, list_entries

    @staticmethod
    def vector_map_legend_layout(feature_name_count: int) -> dict:
        """Return the legend box and the spacing of its entries, as the legacy map laid them out.

        The box height depends on the number of feature names. With more than
        fifteen names the entries are packed closer together. An empty name list
        gives a minimum spacing of 12, since the legacy division by the count is
        not defined then.

        :param feature_name_count: number of feature names in the reagent type.
        :return: dict with "origin" (y of the box bottom), "spacing" (per entry),
            and "height" (box height).
        """
        count = feature_name_count
        spacer = -19 if count > 15 else 65
        coefficient = 12 if count > 15 else 15
        origin_y = _VECTOR_MAP_LEGEND_ORIGIN[1] + spacer - count * coefficient
        spacing = (990 - origin_y) / count if count > 0 else 12
        if spacing < 12:
            spacing = 12
        return {"origin": origin_y - 17, "spacing": spacing, "height": count * spacing + 15}

    @staticmethod
    def draw_vector_map_labels(
        canvas: Canvas,
        sequence_length: int,
        features: list[SequenceFeature],
        feature_colors: dict[str, object],
    ) -> None:
        """Draw the map labels, the lower left heading, and its list entries.

        :param canvas: ReportLab canvas the labels are drawn onto.
        :param sequence_length: length of the vector in bases.
        :param features: features with one based inclusive coordinates.
        :param feature_colors: mapping of feature type to colour.
        :return: None.
        :failure: raises ValueError as plan_vector_map_labels does.
        """
        map_labels, list_entries = SequenceService.plan_vector_map_labels(sequence_length, features, feature_colors)
        label_x, label_y = _VECTOR_MAP_LABEL_ORIGIN

        text = canvas.beginText()
        text.setStrokeColor(black)
        text.setFillColor(black)
        text.setFont("Helvetica-Bold", 10)
        text.setTextOrigin(label_x, label_y - 15)
        text.textOut("Features shorter than 150 nt:")
        canvas.drawText(text)

        for label in map_labels:
            placement = label["placement"]
            canvas.setStrokeColor(label["colour"])
            canvas.setFillColor(label["colour"])
            canvas.setLineWidth(1)
            canvas.saveState()
            canvas.line(placement["anchor"][0], placement["anchor"][1], placement["elbow"][0], placement["elbow"][1])
            canvas.restoreState()
            canvas.setFont("Helvetica-Bold", 11)
            canvas.saveState()
            if placement["align"] == "left":
                canvas.drawString(placement["text"][0], placement["text"][1], label["text"])
            else:
                canvas.drawRightString(placement["text"][0], placement["text"][1], label["text"])
            canvas.restoreState()

        row = label_y - 18
        for entry in list_entries:
            canvas.setStrokeColor(entry["colour"])
            canvas.setFillColor(entry["colour"])
            canvas.saveState()
            canvas.rect(label_x + 5, row - 15, 15, 6, 1, 1)
            canvas.restoreState()
            text = canvas.beginText()
            text.setStrokeColor(entry["colour"])
            text.setFillColor(entry["colour"])
            text.setFont("Helvetica-Bold", 10)
            text.setTextOrigin(label_x + 25, row - 15)
            text.textOut(entry["text"])
            canvas.drawText(text)
            row -= 15

    @staticmethod
    def draw_vector_map_legend(
        canvas: Canvas,
        feature_names: list[str],
        feature_colors: dict[str, object],
    ) -> None:
        """Draw the legend: the cloning sites and linkers, then each feature name with a colour.

        The four cloning site and linker entries are always drawn, and each needs
        a colour. The feature names come from the reagent type, as in the legacy
        routine: a name with no colour, or a colour of None, is not drawn, but it
        still counts towards the height of the box.

        :param canvas: ReportLab canvas the legend is drawn onto.
        :param feature_names: feature names of the reagent type, in any order.
        :param feature_colors: mapping of feature name to colour.
        :return: None.
        :failure: raises ValueError when a cloning site or linker colour is missing.
        """
        for key, _label in _VECTOR_MAP_FIXED_LEGEND:
            if key not in feature_colors:
                raise ValueError("No colour is defined for '" + key + "'.")

        layout = SequenceService.vector_map_legend_layout(len(feature_names))
        legend_x, legend_y = _VECTOR_MAP_LEGEND_ORIGIN
        canvas.setStrokeColor(darkgray)
        canvas.setFillColor(white)
        canvas.saveState()
        canvas.rect(legend_x - 25, layout["origin"], 215, layout["height"], 1, 1)
        canvas.restoreState()

        entries = [(feature_colors[key], label) for key, label in _VECTOR_MAP_FIXED_LEGEND]
        for name in sorted(feature_names):
            colour = feature_colors.get(name)
            if colour is None or name in [key for key, _label in _VECTOR_MAP_FIXED_LEGEND]:
                continue
            entries.append((colour, name.upper()))

        row = legend_y
        for colour, label in entries:
            canvas.setStrokeColor(colour)
            canvas.setFillColor(colour)
            canvas.saveState()
            canvas.rect(legend_x - 15, row - 20, 25, 8, 1, 1)
            canvas.restoreState()
            text = canvas.beginText()
            text.setStrokeColor(colour)
            text.setFillColor(colour)
            text.setFont("Helvetica-Bold", 10)
            text.setTextOrigin(legend_x + 12, row - 20)
            text.textOut(" - " + label)
            canvas.drawText(text)
            row -= 15

    @staticmethod
    def construct_recombination_vector(parent_vector: str, insert_parent_vector: str) -> str:
        """Assemble a recombination vector by replacing its LoxP site.

        The legacy constructRecombSequence routine replaced the single LoxP
        site of a parent vector with the portion of an insert parent vector
        that lies between its two LoxP sites, flanked by the LoxP sites
        themselves, so the assembled vector remains a recombination vector.

        :param parent_vector: DNA sequence of the parent vector holding a
            single LoxP site.
        :param insert_parent_vector: DNA sequence of the insert parent vector
            holding the insert between two LoxP sites.
        :return: the assembled recombination vector sequence.
        :failure: raises ValueError when a sequence is empty, when the parent
            vector holds no LoxP site, or when it holds more than one.
        """
        parent = (parent_vector or "").upper()
        insert_parent = (insert_parent_vector or "").upper()

        if len(parent.strip()) == 0:
            raise ValueError("Empty parent vector sequence.")
        if len(insert_parent.strip()) == 0:
            raise ValueError("Empty insert parent vector sequence.")

        if parent.count(_LOXP_SEQUENCE) > 1:
            raise ValueError("LOXP found more than once on parent vector sequence")
        if parent.count(_LOXP_SEQUENCE) == 0:
            raise ValueError("LOXP sites not found on parent vector sequence")

        insert_start = insert_parent.find(_LOXP_SEQUENCE) + len(_LOXP_SEQUENCE)
        insert_end = insert_parent.rfind(_LOXP_SEQUENCE)
        return parent.replace(_LOXP_SEQUENCE, _LOXP_SEQUENCE + insert_parent[insert_start:insert_end].lower() + _LOXP_SEQUENCE)

    # ------------------------------------------------------------------
    # Restriction analysis
    # ------------------------------------------------------------------

    @staticmethod
    def _restriction_formatted(sequence: str, linear: bool) -> FormattedSeq:
        """Normalize a DNA string and wrap it for Biopython restriction analysis.

        Whitespace is removed because sequences are often pasted with line
        breaks. The text is upper cased, as BioPython's restriction code
        compares case insensitively. IUPAC ambiguity codes are kept because
        degenerate restriction sites are meaningful in this analysis, unlike
        the mass, GC, and Tm functions which reject ambiguous bases.

        :param sequence: input DNA sequence, possibly containing whitespace.
        :param linear: True for a linear molecule, False for a circular one.
        :return: Biopython FormattedSeq carrying the sequence and its topology.
        :failure: raises ValueError when a character outside the IUPAC
            nucleotide alphabet is present.
        """
        cleaned = "".join((sequence or "").split()).upper()
        for char in cleaned:
            if not ("A" <= char <= "Z"):
                raise ValueError(f"Unsupported character '{char}' in DNA sequence; only IUPAC nucleotide codes are allowed.")
        return FormattedSeq(Seq(cleaned), linear=linear)

    @staticmethod
    def find_restriction_sites(
        sequence: str,
        linear: bool = True,
        enzymes: list[str] | None = None,
    ) -> dict[str, list[int]]:
        """Return the restriction map of a DNA sequence.

        The search runs over a Biopython RestrictionBatch, either the full
        known enzyme set or the requested subset. The cut positions follow the
        OpenFreezer convention: one based, pointing at the first base of the
        3' fragment, that is the first base after the cut on the forward strand.
        A circular sequence is searched across the boundary between the last
        and the first base of the molecule.

        :param sequence: input DNA sequence; IUPAC ambiguity codes are allowed
            and degenerate enzyme recognition sites are honoured.
        :param linear: True for a linear molecule, False for a circular one.
        :param enzymes: optional list of enzyme names restricting the search;
            the full enzyme set is used when None.
        :return: mapping of enzyme name to the sorted list of cutting
            positions, empty when the enzyme does not cut the sequence, as in
            the legacy analysis.
        :failure: raises ValueError for unsupported characters or unknown
            enzyme names.
        """
        batch = _ALL_ENZYMES_BATCH if enzymes is None else RestrictionBatch(enzymes)
        formatted = SequenceService._restriction_formatted(sequence, linear)
        analysis = Analysis(batch, formatted, linear=linear)
        results = analysis.full()
        return {str(enzyme): sorted(results[enzyme]) for enzyme in sorted(results, key=str)}

    @staticmethod
    def calculate_digest_bands(
        sequence: str,
        linear: bool = True,
        enzymes: list[str] | None = None,
    ) -> list[int]:
        """Return the sorted sizes of the fragments a restriction digest yields.

        The band sizes are the distances between the sorted cutting positions
        of every enzyme that cuts the sequence, combined across the enzymes and
        sorted. For a linear molecule the fragments are the sequence before the
        first cut, between consecutive cuts, and after the last cut. For a
        circular molecule the fragments wrap from the last cut back to the
        first, so the last band is measured from the final cut to the first one.

        :param sequence: input DNA sequence; IUPAC ambiguity codes are allowed.
        :param linear: True for a linear molecule, False for a circular one.
        :param enzymes: optional list of enzyme names restricting the search;
            the full enzyme set is used when None.
        :return: sorted list of fragment sizes in nucleotides; a molecule with
            no cutting site is a single fragment of the full sequence length.
        :failure: raises ValueError for unsupported characters or unknown
            enzyme names.
        """
        sites = SequenceService.find_restriction_sites(sequence, linear, enzymes)
        cleaned = "".join((sequence or "").split()).upper()
        length = len(cleaned)
        # Two enzymes that cut at the same position, such as isoschizomers,
        # make one cut. Counting the position twice would give a zero-length
        # fragment that the molecule does not contain.
        positions = sorted({cut for cuts in sites.values() for cut in cuts})

        if not positions:
            # An undigested molecule is a single fragment of the full length.
            return [length]

        if linear:
            bands = [positions[0] - 1]
            bands.extend(current - previous for previous, current in zip(positions, positions[1:]))
            bands.append(length - positions[-1] + 1)
        else:
            bands = [current - previous for previous, current in zip(positions, positions[1:])]
            bands.append(length - positions[-1] + positions[0])

        return sorted(bands)

    @staticmethod
    def get_restriction_enzyme(enzyme_name: str) -> dict:
        """Return the cut description for one restriction enzyme.

        The description comes from Biopython's elucidate method, which renders
        the recognition site with the cut positions marked, and the compatible
        end calculation lists the enzymes that produce compatible overhangs.

        :param enzyme_name: name of the enzyme, as used by BioPython, for
            example "EcoRI".
        :return: dictionary with the enzyme name, the recognition site, the
            BioPython cut description, and the enzymes with compatible ends.
        :failure: raises ValueError when the enzyme is not in the known set.
        """
        enzyme = RestrictionBatch([enzyme_name]).get(enzyme_name)
        return {
            "name": str(enzyme),
            "site": enzyme.site,
            "elucidate": enzyme.elucidate(),
            "compatible_ends": [str(e) for e in enzyme.compatible_end()],
        }

    # ------------------------------------------------------------------
    # Vector oligo map
    # ------------------------------------------------------------------

    @staticmethod
    def find_restriction_map_report(reagent_id: str, sequence: str, enzymes: list[str]) -> str:
        """Return the band report of a circular vector for a set of enzymes.

        The legacy rMap_specific routine wrote the reagent identifier with a
        colon, then the sorted band sizes of the digest, then a blank line. A
        reagent with no cut by any of the enzymes has no band line. The bands
        are those of calculate_digest_bands for a circular molecule, which
        matches the legacy band arithmetic.

        :param reagent_id: identifier of the vector, for example "V123".
        :param sequence: DNA sequence of the vector.
        :param enzymes: names of the enzymes to digest with.
        :return: the report text for this vector.
        """
        report = reagent_id + ": \n"
        cleaned = "".join((sequence or "").split())
        if cleaned:
            sites = SequenceService.find_restriction_sites(cleaned, linear=False, enzymes=enzymes)
            if any(sites.values()):
                bands = SequenceService.calculate_digest_bands(cleaned, linear=False, enzymes=enzymes)
                report += str(bands) + "\n"
        report += "\n"
        return report

    @staticmethod
    def find_restriction_analysis_text(reagent_id: str, sequence: str, max_cuts: int | None = None) -> str:
        """Return the full restriction analysis of a linear sequence as text.

        The legacy rMap_full routine ran Biopython's full analysis over every
        known enzyme, with a header naming the reagent, and printed it through
        Biopython's print_that. It opened its output file and never wrote to
        it, so the analysis was never saved. This routine returns the same
        text, and the header and the print_that layout come from Biopython.

        A legacy comment proposed a cap: list only the enzymes that cut at most
        three times, so the map is not filled with frequent cutters. Enzymes
        that cut many times fragment the molecule and are of little use for
        cloning. The proposal was never implemented. Here it is an option.
        When max_cuts is given, the listing keeps the enzymes that cut at least
        once and at most max_cuts times, and drops the enzymes that do not cut.
        When it is None, every enzyme is listed, as the legacy routine did.

        :param reagent_id: identifier of the reagent, used in the header.
        :param sequence: DNA sequence, analysed as linear.
        :param max_cuts: largest number of cut sites an enzyme may have to be
            listed, or None to list every enzyme.
        :return: the text of the analysis, as Biopython prints it.
        :failure: raises ValueError when max_cuts is below one.
        """
        if max_cuts is not None and max_cuts < 1:
            raise ValueError("max_cuts must be at least 1 when it is given.")
        header = "==============================================\n"
        header += "Restriction analysis for " + reagent_id + "\n"
        header += "==============================================\n"
        formatted = SequenceService._restriction_formatted(sequence, linear=True)
        analysis = Analysis(_ALL_ENZYMES_BATCH, formatted, linear=True)
        selection = None
        if max_cuts is not None:
            selection = {enzyme: sites for enzyme, sites in analysis.full().items() if 1 <= len(sites) <= max_cuts}
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            analysis.print_that(selection, title=header + "\n\n")
        return buffer.getvalue()

    @staticmethod
    def find_sequencing_primer_features(vector_sequence: str, oligos: list[dict]) -> list[SequenceFeature]:
        """Return the sequencing primer features mapped onto a vector.

        The legacy drawMap routine collected the sequencing oligos of a
        reagent, kept the oligos that were not flagged failed or do not use,
        and placed a sequencing primer feature on the vector for every oligo
        whose sequence matched, either directly or through its reverse
        complement. The melting temperature of the oligo is carried as the
        feature descriptor, as in the legacy routine.

        :param vector_sequence: DNA sequence of the vector the oligos target.
        :param oligos: sequencing oligo records, each with the keys "id", "lims_id", "sequence", "name", and "status".
        :return: list of sequencing primer features in the order the oligos
            were collected, empty when no oligo matches the vector.
        """
        vector = "".join((vector_sequence or "").split()).lower()
        features = []

        for oligo in oligos:
            status = oligo.get("status") or ""
            if status and status.lower() in ("failed", "do not use"):
                continue

            oligo_sequence = (oligo.get("sequence") or "").strip().lower()
            oligo_tm = SequenceService.calculate_tm(oligo_sequence)
            oligo_id = oligo.get("lims_id") or ""
            oligo_name = oligo.get("name") or ""

            if vector.find(oligo_sequence) >= 0:
                start = vector.find(oligo_sequence) + 1
                end = start + len(oligo_sequence) - 1
                features.append(
                    SequenceFeature("sequencing primer", oligo_id, start, end, "forward", oligo_sequence, oligo_tm),
                )
                continue

            reverse_sequence = SequenceService.reverse_complement(oligo_sequence)
            if vector.find(reverse_sequence) < 0:
                continue

            start = vector.find(reverse_sequence) + 1
            end = start + len(reverse_sequence)
            features.append(
                SequenceFeature("sequencing primer", oligo_id, end - 1, start, "reverse", oligo_sequence, oligo_tm),
            )

        return features

    @staticmethod
    def prepare_oligo_map_features(features: list[SequenceFeature]) -> list[SequenceFeature]:
        """Sort oligo map features by descending size and drop repeats.

        The legacy drawMap routine sorted the features by size, largest first,
        so that short features are not hidden behind long ones, and dropped a
        feature that had already been collected for drawing.

        :param features: sequencing primer features to prepare for drawing.
        :return: sorted list of features with a positive size, largest first,
            empty when no feature has a size.
        """
        sized = [feature for feature in features if feature.get_feature_size() > 0]
        sizes = sorted({feature.get_feature_size() for feature in sized}, reverse=True)
        prepared = []

        for size in sizes:
            for feature in sized:
                if feature.get_feature_size() == size and feature not in prepared:
                    prepared.append(feature)

        return prepared

    @staticmethod
    def draw_oligo_map(
        canvas: Canvas,
        sequence_length: int,
        features: list[SequenceFeature],
        reagent_id: str = "",
        oligo_names: dict | None = None,
        feature_name_colors: dict | None = None,
    ) -> None:
        """Draw the vector oligo map onto a ReportLab canvas.

        The map draws the vector as a circle of radius 200 on a 1500 by 1500
        page, marks unit one at a fixed position inside the circle, draws one
        arc per prepared feature, and lists the sequencing primers below the
        circle.

        :param canvas: ReportLab canvas the map is drawn onto.
        :param sequence_length: length of the vector sequence in nucleotides.
        :param features: prepared oligo map features, as from
            prepare_oligo_map_features.
        :param reagent_id: identifier of the vector being mapped, drawn at the
            centre of the circle.
        :param oligo_names: optional mapping of oligo identifier to display
            name, used for the sequencing primer list.
        :param feature_name_colors: optional mapping of feature type to drawing
            colour, used for the legend and for the arcs.
        :return: None when the map was drawn; ReportLab raises on canvas errors.
        """
        origin_x = _MAP_ORIGIN_X
        origin_y = _MAP_ORIGIN_Y
        radius = _MAP_RADIUS

        canvas.setPageSize(_MAP_PAGE_SIZE)
        canvas.setStrokeColorRGB(0, 0, 0)
        canvas.saveState()
        canvas.circle(origin_x, origin_y, radius)
        canvas.restoreState()

        unit_angle_measure = float(360) / float(sequence_length) if sequence_length > 0 else 0.0

        canvas.setLineWidth(1)
        canvas.setStrokeColor(black)
        canvas.setFillColor(white)
        canvas.saveState()
        marker = canvas.beginPath()
        marker.moveTo(origin_x, origin_y + radius - 14)
        marker.lineTo(origin_x, origin_y + radius - 28)
        marker.lineTo(origin_x + 8, origin_y + radius - 21)
        marker.lineTo(origin_x, origin_y + radius - 14)
        canvas.drawPath(marker, True, True)
        marker_text = canvas.beginText()
        marker_text.setStrokeColor(black)
        marker_text.setFillColor(black)
        marker_text.setFont("Helvetica-Bold", 16)
        marker_text.setTextOrigin(origin_x - 3, origin_y + radius - 50)
        marker_text.textOut("1")
        canvas.drawText(marker_text)
        canvas.restoreState

        colors = feature_name_colors or {}
        feature_names = sorted(colors.keys())
        prev_legend = 1465.0
        if len(feature_names) > 0:
            ox_legend = 1280.0
            oy_legend = 1465.0
            prev_legend = oy_legend
            canvas.setStrokeColor(darkgray)
            canvas.setFillColor(white)
            canvas.saveState()
            origin_spacer = -19 if len(feature_names) > 15 else 65
            coeff = 12 if len(feature_names) > 15 else 15
            origin_legend = prev_legend + origin_spacer - len(feature_names) * coeff
            x = (990 - origin_legend) / len(feature_names)
            if x < 12:
                x = 12
            legend_height = len(feature_names) * x + 55
            canvas.rect(ox_legend - 25, origin_legend - 35, 215, legend_height, 1, 1)
            canvas.restoreState

            for feature_name in feature_names:
                color = colors[feature_name]
                if feature_name in ("5' cloning site", "3' cloning site", "5' linker", "3' linker"):
                    continue
                if not color:
                    continue
                canvas.setStrokeColor(color)
                canvas.setFillColor(color)
                canvas.saveState()
                canvas.rect(1280 - 15, prev_legend - 20, 25, 8, 1, 1)
                text = canvas.beginText()
                text.setStrokeColor(color)
                text.setFillColor(color)
                text.setFont("Helvetica-Bold", 10)
                text.setTextOrigin(1280 + 12, prev_legend - 20)
                text.textOut(" - " + feature_name.upper())
                canvas.drawText(text)
                canvas.restoreState
                prev_legend = prev_legend - 15

        canvas.setStrokeColor(_MAP_SEQUENCING_PRIMER_COLOR)
        canvas.setFillColor(_MAP_SEQUENCING_PRIMER_COLOR)
        canvas.saveState()
        canvas.rect(1280 - 15, prev_legend - 20, 25, 8, 1, 1)
        text = canvas.beginText()
        text.setStrokeColor(black)
        text.setFillColor(black)
        text.setFont("Helvetica-Bold", 10)
        text.setTextOrigin(1280 + 12, prev_legend - 20)
        text.textOut(" - " + "SEQUENCING PRIMER")
        canvas.drawText(text)
        canvas.restoreState

        canvas.setFont("Helvetica-Bold", 32)
        canvas.setFillColor(black)
        canvas.saveState()
        canvas.drawCentredString(origin_x, origin_y + 35, reagent_id)
        canvas.drawCentredString(origin_x, origin_y + 10, "nt 1 - " + str(sequence_length))
        canvas.restoreState

        fStartPos = sorted(feature.get_feature_start() for feature in features)

        for feature in features:
            fType = feature.get_feature_type()
            fValue = feature.get_feature_name()
            fSize = feature.get_feature_size()
            if fType == "sequencing primer":
                fColor = _MAP_SEQUENCING_PRIMER_COLOR
                textColor = black
                oligo_id = fValue
                oligo_name = (oligo_names or {}).get(oligo_id, "")
                if oligo_name:
                    fValue = fValue + " " + oligo_name
            else:
                fColor = colors.get(fType)
                textColor = fColor

            if _is_cdna_feature(fType):
                fValue = "cDNA Insert"
            elif fType == "promoter":
                fValue = fValue + " " + fType

            fStart = feature.get_feature_start()
            fEnd = feature.get_feature_end()
            fTxt = fValue + " (" + str(fStart) + "-" + str(fEnd) + ")"

            if fSize > 0:
                f_start = fStart * unit_angle_measure
                startAngle = 90 - f_start
                f_end_angle = 90 - fEnd * unit_angle_measure
                endAngle = f_end_angle
                extAngle = -1 * (fEnd * unit_angle_measure - f_start)

                x1 = origin_x - radius
                y1 = origin_y - radius
                x2 = origin_x + radius
                y2 = origin_y + radius

                p = canvas.beginPath()
                canvas.setLineWidth(10)
                canvas.setLineJoin(1)
                canvas.setStrokeColor(fColor)
                canvas.saveState()
                canvas.arc(x1, y1, x2, y2, startAngle, extAngle)
                canvas.drawPath(p)
                canvas.restoreState

                startAngle_rad = (startAngle * math.pi) / 180.0
                endAngle_rad = (endAngle * math.pi) / 180.0

                canvas.setStrokeColor(fColor)
                canvas.setFillColor(fColor)
                canvas.setFont("Helvetica-Bold", 9)
                canvas.saveState()
                arc_x_start = origin_x + (radius + 5) * math.cos(startAngle_rad)
                arc_y_start = origin_y + (radius + 5) * math.sin(startAngle_rad)
                arc_x_end = origin_x + (radius + 5) * math.cos(endAngle_rad)
                arc_y_end = origin_y + (radius + 5) * math.sin(endAngle_rad)
                canvas.setStrokeColor(fColor)
                canvas.setFillColor(fColor)
                canvas.setFont("Helvetica-Bold", 12)
                canvas.saveState()
                delta = 45

                if fStart < sequence_length / 2:
                    if arc_y_start > origin_y:
                        fInd = fStartPos.index(fStart)
                        fY = len(fStartPos) - fInd
                        canvas.setStrokeColor(fColor)
                        canvas.setFillColor(fColor)
                        canvas.setLineWidth(1)
                        canvas.saveState()
                        canvas.line(
                            arc_x_start,
                            arc_y_start,
                            arc_x_start + abs(math.sin(delta)) * (fInd * 10),
                            arc_y_start + abs(math.cos(delta)) * (fY * 10),
                        )
                        canvas.setStrokeColor(textColor)
                        canvas.setFillColor(textColor)
                        canvas.setFont("Helvetica-Bold", 8)
                        canvas.saveState()
                        canvas.drawString(
                            arc_x_start + abs(math.sin(delta)) * (fInd * 10) + 2,
                            arc_y_start + abs(math.cos(delta)) * (fY * 10) - math.cos(delta) * 0.9,
                            fTxt,
                        )
                        canvas.restoreState
                    else:
                        fInd = fStartPos.index(fStart)
                        fY = len(fStartPos) - fInd
                        canvas.setStrokeColor(fColor)
                        canvas.setFillColor(fColor)
                        canvas.setLineWidth(1)
                        canvas.saveState()
                        canvas.line(
                            arc_x_start,
                            arc_y_start,
                            arc_x_start + abs(math.sin(delta)) * (fY * 10),
                            arc_y_start - abs(math.cos(delta)) * (fInd * 10),
                        )
                        canvas.setStrokeColor(textColor)
                        canvas.setFillColor(textColor)
                        canvas.setFont("Helvetica-Bold", 8)
                        canvas.saveState()
                        canvas.drawString(
                            arc_x_start + abs(math.sin(delta)) * (fY * 10) + 2,
                            arc_y_start - abs(math.cos(delta)) * (fInd * 10) - math.cos(delta) * 0.9,
                            fTxt,
                        )
                        canvas.restoreState
                else:
                    if arc_y_start > origin_y:
                        fInd = fStartPos.index(fStart)
                        fY = len(fStartPos) - fInd
                        canvas.setStrokeColor(fColor)
                        canvas.setFillColor(fColor)
                        canvas.setLineWidth(1)
                        canvas.saveState()
                        canvas.line(
                            arc_x_start,
                            arc_y_start,
                            arc_x_start - abs(math.sin(delta)) * (fY * 10),
                            arc_y_start + abs(math.cos(delta)) * (fInd * 10),
                        )
                        canvas.setStrokeColor(textColor)
                        canvas.setFillColor(textColor)
                        canvas.setFont("Helvetica-Bold", 8)
                        canvas.saveState()
                        canvas.drawRightString(
                            arc_x_start - abs(math.sin(delta)) * (fY * 10) + 2,
                            arc_y_start + abs(math.cos(delta)) * (fInd * 10),
                            fTxt,
                        )
                        canvas.restoreState
                    else:
                        fInd = fStartPos.index(fStart)
                        fY = len(fStartPos) - fInd
                        canvas.setStrokeColor(fColor)
                        canvas.setFillColor(fColor)
                        canvas.setLineWidth(1)
                        canvas.saveState()
                        canvas.line(
                            arc_x_start,
                            arc_y_start,
                            arc_x_start - abs(math.sin(delta)) * (fInd * 10),
                            arc_y_start - abs(math.cos(delta)) * (fY * 10),
                        )
                        canvas.setStrokeColor(textColor)
                        canvas.setFillColor(textColor)
                        canvas.setFont("Helvetica-Bold", 8)
                        canvas.saveState()
                        canvas.drawRightString(
                            arc_x_start - abs(math.sin(delta)) * (fInd * 10) - 2,
                            arc_y_start - abs(math.cos(delta)) * (fY * 10) - math.cos(delta) * 12,
                            fTxt,
                        )
                        canvas.restoreState

        prev_legend = 1365
        text = canvas.beginText()
        text.setStrokeColor(black)
        text.setFillColor(black)
        text.setFont("Helvetica-Bold", 10)
        text.setTextOrigin(40, prev_legend - 15)
        text.textOut("Sequencing primers for " + reagent_id + ":")
        canvas.drawText(text)
        canvas.restoreState

        prev_legend = prev_legend - 18
        fColor = _MAP_SEQUENCING_PRIMER_COLOR

        tmp_oligos: dict[int, list[SequenceFeature]] = {}
        for feature in features:
            tmp_oligos.setdefault(feature.get_feature_start(), []).append(feature)

        for oligo_start in sorted(tmp_oligos):
            for feature in tmp_oligos[oligo_start]:
                oligo_id = feature.get_feature_name()
                oligo_tm = feature.get_feature_descriptor_name()
                oligo_end = feature.get_feature_end()
                oligo_dir = feature.get_feature_direction()
                oligo_name = (oligo_names or {}).get(oligo_id, "")
                canvas.setStrokeColor(fColor)
                canvas.setFillColor(fColor)
                canvas.saveState()
                canvas.rect(45, prev_legend - 15, 15, 6, 1, 1)
                canvas.restoreState
                text = canvas.beginText()
                text.setStrokeColor(black)
                text.setFillColor(black)
                text.setFont("Helvetica-Bold", 10)
                text.setTextOrigin(65, prev_legend - 15)
                if len(oligo_name) > 0:
                    text.textOut(oligo_id + ": " + oligo_name + " (" + str(oligo_start) + "-" + str(oligo_end) + "), " + oligo_dir)
                else:
                    text.textOut(oligo_id + ": (" + str(oligo_start) + "-" + str(oligo_end) + "), " + oligo_dir)
                canvas.drawText(text)
                canvas.restoreState
                prev_legend = prev_legend - 15

        canvas.showPage()
        canvas.save()

    @staticmethod
    def find_sequencing_primer_map(
        vector_id: str,
        vector_sequence: str,
        oligos: list[dict],
        features: list[SequenceFeature] | None = None,
        cdna_start: int = 0,
        cdna_end: int = 0,
    ) -> str:
        """Return the sequencing primer mapping content for a vector.

        The legacy getOligos routine built the sequencing primer content of a
        vector: the header with the vector length and the optional cDNA
        bounds, one block per sequencing oligo whose sequence matched the
        vector or its reverse complement, the positions and the melting
        temperature of the oligo, and the vector features that overlapped the
        oligo.

        :param vector_id: identifier of the vector being mapped, as in the
            legacy routine.
        :param vector_sequence: DNA sequence of the vector the oligos target.
        :param oligos: sequencing oligo records, each with the keys "id", "lims_id", "sequence", "name", and "status".
        :param features: vector features the oligos can overlap; the features
            that overlap an oligo are listed under it.
        :param cdna_start: one based inclusive start coordinate of the cDNA
            portion of the vector, zero when unresolved.
        :param cdna_end: one based inclusive end coordinate of the cDNA
            portion of the vector, zero when unresolved.
        :return: the text content of the sequencing primer map, ending with the
            legacy note about exact matches.
        """
        seq = "".join((vector_sequence or "").split()).lower()
        feature_list = features or []

        content = "\nSequencing Primers for " + vector_id + "\n\nVector length: " + str(len(seq.strip())) + " nt\n"
        if cdna_start > 0:
            content += "\ncDNA: " + str(cdna_start) + "-" + str(cdna_end) + "\n"

        tmp_features: dict[SequenceFeature, list[SequenceFeature]] = {}

        for oligo in oligos:
            status = oligo.get("status") or ""
            if status and status.lower() in ("failed", "do not use"):
                continue

            oligo_sequence = (oligo.get("sequence") or "").strip().lower()
            oligo_tm = SequenceService.calculate_tm(oligo_sequence)
            oligo_id = oligo.get("lims_id") or ""
            oligo_name = oligo.get("name") or ""

            overlapping = []
            if seq.find(oligo_sequence) >= 0:
                fStart = seq.find(oligo_sequence) + 1
                fEnd = fStart + len(oligo_sequence) - 1
                direction = "forward"

                for f_tmp in feature_list:
                    tStart = f_tmp.get_feature_start()
                    tEnd = f_tmp.get_feature_end()
                    if (tStart >= fStart and tEnd <= fEnd) or (tEnd >= fStart and tEnd <= fEnd) or (tStart >= fStart and tStart <= fEnd) or (tStart <= fStart and tEnd >= fEnd):
                        overlapping.append(f_tmp)

            else:
                revSeq = SequenceService.reverse_complement(oligo_sequence)
                if seq.find(revSeq) < 0:
                    continue
                fStart = seq.find(revSeq) + 1
                fEnd = fStart + len(revSeq)
                revStart = fEnd - 1
                revEnd = fStart
                direction = "reverse"

                for f_tmp in feature_list:
                    tStart = f_tmp.get_feature_start()
                    tEnd = f_tmp.get_feature_end()
                    if (tStart >= revStart and tEnd <= revEnd) or (tEnd >= revStart and tEnd <= revEnd) or (tStart >= revStart and tStart <= revEnd) or (tStart <= revStart and tEnd >= revEnd):
                        overlapping.append(f_tmp)

                fStart = revEnd
                fEnd = revStart

            oFeature = SequenceFeature(oligo_name, oligo_id, fStart, fEnd, direction, oligo_sequence, oligo_tm)
            tmp_features[oFeature] = overlapping

        tmp_oligos: dict[int, list[SequenceFeature]] = {}

        for tmp_feature in tmp_features.keys():
            oligo_start = tmp_feature.get_feature_start()

            if oligo_start in tmp_oligos:
                tmp_o_list = tmp_oligos[oligo_start]
            else:
                tmp_o_list = []
                tmp_oligos[oligo_start] = tmp_feature

            tmp_o_list.append(tmp_feature)
            tmp_oligos[oligo_start] = tmp_o_list

        for oligo_start in sorted(tmp_oligos):
            oFeatures = tmp_oligos[oligo_start]

            for tmp_feature in oFeatures:
                overlapping = tmp_features[tmp_feature]

                oligo_name = tmp_feature.get_feature_type()
                oligo_lims_id = tmp_feature.get_feature_name()
                oligo_seq = tmp_feature.get_feature_descriptor_type()
                tm = tmp_feature.get_feature_descriptor_name()

                fStart = tmp_feature.get_feature_start()
                fEnd = tmp_feature.get_feature_end()
                direction = tmp_feature.get_feature_direction()

                if oligo_name:
                    content += "\n--------------------------------------------------\n" + oligo_lims_id + " " + oligo_name + ": " + oligo_seq + ", " + direction + "\n\n"
                else:
                    content += "\n--------------------------------------------------\n" + oligo_lims_id + ": " + oligo_seq + ", " + direction + "\n\n"

                content += "Start position = " + str(fStart) + "\n"
                content += "Stop position = " + str(fEnd) + "\n"
                content += "\nTm: " + str(tm) + "ºC\n"

                if len(overlapping) > 0:
                    content += "\nOverlapping features:\n"

                    for f_tmp in overlapping:
                        tmp_fStart = f_tmp.get_feature_start()
                        tmp_fEnd = f_tmp.get_feature_end()

                        label = _feature_overlap_label(f_tmp.get_feature_type(), f_tmp.get_feature_name())
                        content += label + ": " + str(tmp_fStart) + "-" + str(tmp_fEnd) + "\n"

        content += "\n--------------------------------------------------\n\nNOTE: Only Oligos in OpenFreezer whose protocol is 'sequencing' and whose sequence is an exact match to the vector are reported.\n"
        return content

    @staticmethod
    def find_genbank_content(
        vector_name: str,
        vector_sequence: str,
        vector_type: str,
        vector_description: str,
        vector_comments: str,
        vector_source: str,
        accession: str,
        features: list[SequenceFeature],
        organism: str = "",
        insert_name: str = "",
        alternate_ids: list[str] | None = None,
        entrez_gene_id: str = "",
        protein_sequence: str = "",
    ) -> str:
        """Return the GenBank format content for a vector.

        The legacy OpenFreezer routine assembled the GenBank text of a vector:
        the LOCUS, DEFINITION, and REFERENCE header lines, one FEATURES block
        entry per vector feature with its qualifiers, and the ORIGIN sequence
        lines.

        :param vector_name: name of the vector as used in the LOCUS line.
        :param vector_sequence: DNA sequence of the vector being exported.
        :param vector_type: vector type used in the DEFINITION line.
        :param vector_description: vector description used in the DEFINITION
            line.
        :param vector_comments: vector comments used in the COMMENT line.
        :param vector_source: reagent source used in the AUTHORS line.
        :param accession: accession number of the vector, used in the ACCESSION
            line and in the cDNA feature note.
        :param features: vector features used to build the FEATURES block, as
            from find_sequencing_primer_features or the sequence feature store.
        :param organism: species of the insert, used for the cDNA feature
            organism qualifier.
        :param insert_name: name of the insert, used for the cDNA feature gene
            qualifier.
        :param alternate_ids: alternate identifiers of the insert, used for the
            cDNA feature note; empty when the insert has none.
        :param entrez_gene_id: Entrez gene identifier of the insert, used for
            the cDNA feature database cross reference.
        :param protein_sequence: translated protein sequence of the insert, used
            for the cDNA feature translation qualifier.
        :return: the GenBank format text of the vector, ending with the ORIGIN
            sequence lines.
        """
        seq = "".join((vector_sequence or "").split()).upper()
        seq_length = len(seq)
        # The GenBank date is day, upper case three letter month, and year.
        locus_date = date.today().strftime("%d-%b-%Y").upper()

        gbk_content = ""
        gbk_content += "LOCUS       " + vector_name + "      " + str(seq_length) + " bp    DNA   CIRCULAR        " + locus_date + "\n"
        gbk_content += "DEFINITION  " + vector_type + ", " + vector_description + "\n"
        gbk_content += "ACCESSION   " + accession + "\n"
        gbk_content += "KEYWORDS    .\n"
        gbk_content += "SOURCE      .\n"
        gbk_content += "  ORGANISM  .\n"
        gbk_content += "REFERENCE   1  (bases 1 to " + str(seq_length) + ")\n"
        gbk_content += "  AUTHORS   " + vector_source + "\n"
        gbk_content += "  JOURNAL   Unpublished\n"
        gbk_content += "COMMENT     " + vector_comments + "\n"
        gbk_content += "FEATURES             Location/Qualifiers\n"
        gbk_content += "     source          1.." + str(seq_length) + "\n"

        for feature in features:
            fType = feature.get_feature_type()
            fVal = feature.get_feature_name()
            fStart = feature.get_feature_start()
            fEnd = feature.get_feature_end()
            fDir = feature.get_feature_direction()
            fDescr = feature.get_feature_descriptor_name()

            fTypeLower = (fType or "").lower()

            if _is_cdna_feature(fTypeLower):
                if fEnd > 0:
                    cdna_start = fStart
                    cdna_end = fEnd
                    cdna_length = fEnd - fStart + 1
                else:
                    cdna_start = 0
                    cdna_end = 0
                    cdna_length = 0

                location = (
                    "complement(" + str(cdna_start) + ".." + str(cdna_end) + ")"
                    if fDir == "reverse"
                    else str(cdna_start) + ".." + str(cdna_end)
                )
                gbk_content += "     CDS" + " " * 13 + location + "\n"
                organism_title = " ".join(
                    word[:1].upper() + word[1:] for word in (organism or "").split()
                )
                gbk_content += " " * 21 + "/organism=" + organism_title + "\n"
                gbk_content += " " * 21 + "/gene=" + insert_name + "\n"
                gbk_content += " " * 21 + "/note=accession: " + accession + "\n"
                if alternate_ids is not None and len(alternate_ids) > 0:
                    alt_note = " ".join(alternate_ids) + " "
                else:
                    alt_note = (alternate_ids or "")
                gbk_content += " " * 21 + "/note=" + alt_note + "\n"
                if entrez_gene_id:
                    gbk_content += " " * 21 + "/db_xref=GeneID:" + entrez_gene_id + "\n"
                if protein_sequence:
                    gbk_content += " " * 21 + "/translation=" + protein_sequence + "\n"
                gbk_content += " " * 21 + "/SECDrawas=Gene\n"

            elif fTypeLower in ("selectable marker", "tag"):
                location = (
                    "complement(" + str(fStart) + ".." + str(fEnd) + ")"
                    if fDir == "reverse"
                    else str(fStart) + ".." + str(fEnd)
                )
                gbk_content += "     CDS" + " " * 13 + location + "\n"
                gbk_content += " " * 21 + "/note=" + fType + "\n"
                gbk_content += " " * 21 + "/gene=" + fVal + "\n"
                gbk_content += " " * 21 + "/SECDrawas=Region\n"

            elif fTypeLower == "promoter":
                if fDir == "reverse":
                    gbk_content += "     promoter        complement(" + str(fStart) + ".." + str(fEnd) + ")\n"
                else:
                    gbk_content += "     promoter        " + str(fStart) + ".." + str(fEnd) + "\n"
                gbk_content += " " * 21 + "/note=" + fType + "\n"
                gbk_content += " " * 21 + "/gene=" + fVal + "\n"
                gbk_content += " " * 21 + "/SECDrawas=Region\n"

            elif fTypeLower == "polya tail":
                if fDir == "reverse":
                    gbk_content += "     polyA_signal    complement(" + str(fStart) + ".." + str(fEnd) + ")\n"
                else:
                    gbk_content += "     polyA_signal    " + str(fStart) + ".." + str(fEnd) + "\n"
                gbk_content += " " * 21 + "/note=" + fType + "\n"
                gbk_content += " " * 21 + "/gene=" + fVal + "\n"
                gbk_content += " " * 21 + "/SECDrawas=Region\n"

            elif fTypeLower == "origin of replication":
                if fDir == "reverse":
                    gbk_content += "     rep_origin      complement(" + str(fStart) + ".." + str(fEnd) + ")\n"
                else:
                    gbk_content += "     rep_origin      " + str(fStart) + ".." + str(fEnd) + "\n"
                gbk_content += " " * 21 + "/note=" + fType + "\n"
                gbk_content += " " * 21 + "/gene=" + fVal + "\n"
                gbk_content += " " * 21 + "/SECDrawas=Region\n"

            elif fTypeLower == "intron":
                if fDir == "reverse":
                    gbk_content += "     intron          complement(" + str(fStart) + ".." + str(fEnd) + ")\n"
                else:
                    gbk_content += "     intron          " + str(fStart) + ".." + str(fEnd) + "\n"
                gbk_content += " " * 21 + "/note=" + fType + "\n"
                gbk_content += " " * 21 + "/gene=" + fVal + "\n"
                gbk_content += " " * 21 + "/SECDrawas=Region\n"

            else:
                if fDir == "reverse":
                    gbk_content += "     misc_feature    complement(" + str(fStart) + ".." + str(fEnd) + ")\n"
                else:
                    gbk_content += "     misc_feature    " + str(fStart) + ".." + str(fEnd) + "\n"
                gbk_content += " " * 21 + "/note=" + fType + "\n"
                gbk_content += " " * 21 + "/gene=" + fVal + "\n"
                gbk_content += " " * 21 + "/SECDrawas=Region\n"

        gbk_content += "\nORIGIN\n"
        chunks = [seq[start : start + 10] for start in range(0, len(seq), 10)]
        tokens = chunks + [""]
        for i in range(len(tokens)):
            if i % 6 == 0:
                if i > 0:
                    gbk_content += "\n"
                num_spaces = 10 - len(str(i * 10 + 1))
                gbk_content += " " * (num_spaces - 1) + str(i * 10 + 1) + " "
            gbk_content += tokens[i] + " "
        gbk_content += tokens[-1] + "\n//\n"

        return gbk_content

    @staticmethod
    def find_fasta_content(
        export_type: str,
        identifier: str,
        name: str,
        sequence: str = "",
        orf_start: int = 0,
        orf_end: int = 0,
    ) -> str:
        """Return the FASTA format content for one sequence export.

        The legacy OpenFreezer routine assembled the FASTA text of a sequence:
        the identifier line, the sequence body, and the closing line. The DNA
        and RNA exports name the sequence length, and the protein export names
        the translated window of the longest open reading frame.

        :param export_type: sequence kind of the export, "DNA", "Protein", or
            "RNA", as selected by the legacy export handler.
        :param identifier: identifier of the sequence as used in the header.
        :param name: name of the sequence as used in the header.
        :param sequence: sequence body of the export, empty when unresolved.
        :param orf_start: one based start coordinate of the translated window,
            zero when the export is not a protein translation.
        :param orf_end: one based end coordinate of the translated window, zero
            when the export is not a protein translation.
        :return: the FASTA format text of the sequence, or empty content for an
            unknown export type.
        """
        kind = (export_type or "").lower()
        header = ""
        body = ""

        if kind == "dna":
            body = "".join((sequence or "").split())
            header = ">" + identifier + ": " + name + "; length " + str(len(body))
        elif kind == "protein":
            body = (sequence or "").strip()
            window = " (translation of the longest ORF at nt " + str(orf_start) + "-" + str(orf_end) + ")"
            header = ">" + identifier + ": " + name + "; length " + str(len(body)) + window
        elif kind == "rna":
            body = "".join((sequence or "").split())
            header = ">" + identifier + ": " + name + "; length " + str(len(body))

        if not header:
            return ""

        # The legacy code wrote the separators as the two characters backslash
        # and r, because PHP single quoted strings do not expand escape
        # sequences, so FASTA readers saw one line with no sequence. Line feeds
        # are written instead, and whitespace is removed from the body, because
        # FASTA bodies cannot contain spaces.
        return header + "\n" + body + "\n"
