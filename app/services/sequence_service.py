# ReagentVault sequence service.
#
# Role: computes the sequence properties that OpenFreezer calculated over DNA
# reagents and vectors: nucleotide squeezing, GC content, molecular weight,
# melting temperature, reverse complement, translation, and peptide mass.
#
# Direction of control: the service exposes pure functions over sequence
# strings; no database state is consulted.
#
# Known gaps: only the DNA calculations of the legacy DNAHandler and the
# translation paths of the legacy ProteinHandler are ported so far; degenerate
# codon handling and RNA calculations are pending.

from Bio.Seq import Seq


class ProteinSequence:
    """Represents a protein sequence result of an OpenFreezer translation."""

    def __init__(
        self,
        sequence: str = "",
        frame: int = 0,
        start: int = 0,
        end: int = 0,
        peptide_mass: float = 0.0,
    ) -> None:
        """Create a protein sequence record.

        :param sequence: translated protein sequence.
        :param frame: one based translation frame the sequence came from.
        :param start: sequence start coordinate.
        :param end: sequence end coordinate.
        :param peptide_mass: protein molecular weight in kilodaltons.
        """
        self.sequence = sequence
        self.frame = frame
        self.seq_start = start
        self.seq_end = end
        self.peptide_mass = peptide_mass

    def get_sequence(self) -> str:
        """Return the translated protein sequence.

        :return: protein sequence string.
        """
        return self.sequence

    def get_seq_start(self) -> int:
        """Return the sequence start coordinate.

        :return: zero based start coordinate.
        """
        return self.seq_start

    def get_seq_end(self) -> int:
        """Return the sequence end coordinate.

        :return: zero based end coordinate.
        """
        return self.seq_end

    def get_peptide_mass(self) -> float:
        """Return the protein molecular weight in kilodaltons.

        :return: protein molecular weight in kilodaltons.
        """
        return self.peptide_mass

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


# Amino acid assigned to each DNA triplet. Mirrors the legacy ProteinHandler
# codon table, including stop codons and the ambiguous nucleotides.
_TRIPHLET_TABLE = {
    "TTT": "F", "TCT": "S", "TAT": "Y", "TGT": "C", "TTC": "F", "TCC": "S", "TAC": "Y", "TGC": "C",
    "TTA": "L", "TCA": "S", "TAA": "*", "TGA": "*", "TTG": "L", "TCG": "S", "TAG": "*", "TGG": "W",
    "CTT": "L", "CCT": "P", "CAT": "H", "CGT": "R", "CTC": "L", "CCC": "P", "CAC": "H", "CGC": "R",
    "CTA": "L", "CCA": "P", "CAA": "Q", "CGA": "R", "CTG": "L", "CCG": "P", "CAG": "Q", "CGG": "R",
    "ATT": "I", "ACT": "T", "AAT": "N", "AGT": "S", "ATC": "I", "ACC": "T", "AAC": "N", "AGC": "S",
    "ATA": "I", "ACA": "T", "AAA": "K", "AGA": "R", "ATG": "M", "ACG": "T", "AAG": "K", "AGG": "R",
    "GTT": "V", "GCT": "A", "GAT": "D", "GGT": "G", "GTC": "V", "GCC": "A", "GAC": "D", "GGC": "G",
    "GTA": "V", "GCA": "A", "GAA": "E", "GGA": "G", "GTG": "V", "GCG": "A", "GAG": "E", "GGG": "G",
}

_AMINO_ACID_MASSES = {
    "A": 71.08, "C": 103.14, "D": 115.09, "E": 129.12, "F": 147.18, "G": 57.05, "H": 137.14, "I": 113.16,
    "K": 128.17, "L": 113.16, "M": 131.19, "N": 114.1, "P": 97.12, "Q": 128.13, "R": 156.19, "S": 87.08,
    "T": 101.11, "V": 99.13, "W": 186.21, "Y": 163.18,
}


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
        form, dropping all other characters.

        :param sequence: input sequence that may contain non nucleotide
            characters.
        :return: filtered sequence retaining only nucleotide characters.
        """
        allowed = ("A", "a", "C", "c", "G", "g", "T", "t", "N", "n")
        return "".join(char for char in sequence if char in allowed)

    # ------------------------------------------------------------------
    # GC content
    # ------------------------------------------------------------------

    @staticmethod
    def calculate_gc(sequence: str) -> float:
        """Calculate the GC content of a DNA sequence as a percentage.

        The percentage is the share of G and C nucleotides in the sequence,
        rounded to two decimal places.

        :param sequence: input DNA sequence.
        :return: GC percentage, or 0 when the sequence is empty.
        """
        seq = SequenceService.squeeze(sequence.upper()).strip()
        if len(seq) > 0:
            gc_cont = 100 * (float(seq.count("G")) + float(seq.count("C"))) / float(len(seq))
            return round(gc_cont, 2)
        return 0

    # ------------------------------------------------------------------
    # Molecular weight
    # ------------------------------------------------------------------

    @staticmethod
    def calculate_mw(sequence: str) -> float:
        """Calculate the molecular weight of a DNA sequence.

        The weight is the sum of the weighted nucleotide base masses minus a
        constant single stranded fragment correction, rounded to two decimal
        places. An empty sequence yields -1.

        :param sequence: input DNA sequence.
        :return: molecular weight rounded to two decimals, or -1 when empty.
        """
        seq = sequence.upper()
        if len(seq) == 0:
            return -1

        mw_dict = {"A": 313.209, "G": 329.208, "C": 289.184, "T": 304.196}
        num_a = float(seq.count("A"))
        num_c = float(seq.count("C"))
        num_g = float(seq.count("G"))
        num_t = float(seq.count("T"))

        base_weight = num_a * mw_dict["A"] + num_c * mw_dict["C"] + num_g * mw_dict["G"] + num_t * mw_dict["T"]
        mw = base_weight - 61.964
        return round(mw, 2)

    # ------------------------------------------------------------------
    # Melting temperature
    # ------------------------------------------------------------------

    @staticmethod
    def calculate_tm(sequence: str) -> float:
        """Calculate the melting temperature of a DNA sequence.

        For sequences shorter than 14 bases the Tm is the pooled
        approximation `2 * (A + T) + 4 * (G + C)`. For longer sequences the
        empirical formula `64.9 + 41.0 * (G + C - 16.4) / length` applies. The
        result is rounded to two decimals.

        :param sequence: input DNA sequence.
        :return: melting temperature rounded to two decimals, or -1 when the
            sequence is empty.
        """
        seq = sequence.upper()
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

    # ------------------------------------------------------------------
    # Reverse complement
    # ------------------------------------------------------------------

    @staticmethod
    def reverse_complement(sequence: str) -> str:
        """Return the reverse complement of a DNA sequence.

        The complement is computed with Biopython and the result is lower
        cased, matching the legacy behaviour.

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

        The mass is the sum of the amino acid residue masses plus a water
        mass, returned in kilodaltons. Unknown amino acids such as X yield 0.
        Ambiguous amino acids B and Z resolve to D and E respectively.

        :param protein: input protein sequence.
        :return: protein molecular weight in kilodaltons.
        """
        seq = (protein or "").replace("\r", "\n").replace("\t", " ").strip()
        if len(seq) == 0 or seq.upper().find("X") >= 0:
            return 0.0

        mw = 0.0
        for aa in seq:
            if aa == "*":
                break
            upper = aa.upper()
            if upper in _AMINO_ACID_MASSES:
                mw += _AMINO_ACID_MASSES[upper]
            elif upper == "B":
                mw += _AMINO_ACID_MASSES["D"]
            elif upper == "Z":
                mw += _AMINO_ACID_MASSES["E"]

        mw += 18.0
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
        ``non-coding``; an unrecognized value falls through with empty
        coordinates.

        :param sequence: input DNA sequence.
        :param frame: one based translation frame.
        :param open_closed: open/closed mode string.
        :return: ProteinSequence carrying the translated sequence and its DNA
            coordinates, or None for the non coding mode.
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
                if codon in _TRIPHLET_TABLE:
                    if codon != "ATG" and len(protein) == 0:
                        start += 3
                    elif _TRIPHLET_TABLE[codon] == "*":
                        protein = ""
                        break
                    else:
                        if codon == "ATG" and len(protein) == 0:
                            seq_start = start + 1
                        protein += _TRIPHLET_TABLE[codon]
                        start += 3
                else:
                    start += 3
            seq_end = seq_start + len(protein) * 3 - 1

        elif mode in ("open no atg", "open, no atg"):
            seq_start = frame
            while start < seq_len:
                codon = seq[start : start + 3]
                if codon in _TRIPHLET_TABLE:
                    if _TRIPHLET_TABLE[codon] == "*":
                        protein = ""
                        break
                    protein += _TRIPHLET_TABLE[codon]
                    start += 3
                else:
                    start += 3
            seq_end = seq_start + len(protein) * 3 - 1

        elif mode == "closed with atg":
            while start < seq_len:
                codon = seq[start : start + 3]
                if codon in _TRIPHLET_TABLE:
                    if codon != "ATG" and len(protein) == 0:
                        start += 3
                    elif codon == "ATG" and len(protein) == 0:
                        seq_start = start + 1
                        protein += _TRIPHLET_TABLE[codon]
                        start += 3
                    else:
                        protein += _TRIPHLET_TABLE[codon]
                        if _TRIPHLET_TABLE[codon] != "*":
                            start += 3
                        else:
                            seq_end = start + 3
                            break
                else:
                    start += 3

        elif mode in ("closed, no atg", "closed no atg"):
            seq_start = frame
            while start < seq_len:
                codon = seq[start : start + 3]
                if codon in _TRIPHLET_TABLE:
                    protein += _TRIPHLET_TABLE[codon]
                    if _TRIPHLET_TABLE[codon] != "*":
                        start += 3
                    else:
                        seq_end = start + 3
                        break
                else:
                    start += 3

        elif mode == "special cdna with utrs":
            while start < seq_len:
                codon = seq[start : start + 3]
                if codon in _TRIPHLET_TABLE:
                    protein += _TRIPHLET_TABLE[codon]
                    start += 3
                else:
                    start += 3
            last_stop_index = len(protein)
            longest_sub = ""
            longest = -1
            original = protein
            if protein.find("*") < 0:
                return None
            while last_stop_index > 0:
                tmp_end_1 = protein.rfind("*")
                sub1 = protein[0:tmp_end_1]
                tmp_end_2 = sub1.rfind("*")
                sub2 = sub1[tmp_end_2 + 1 :]
                met_index = sub2.find("M")
                if met_index >= 0:
                    tmp_orf = sub2[met_index:]
                    if len(tmp_orf) > longest:
                        longest_sub = tmp_orf
                        longest = len(tmp_orf)
                protein = sub1
                last_stop_index = len(protein)
            if len(longest_sub) > 0:
                sub_start = original.find(longest_sub)
                sub_end = sub_start + len(longest_sub)
                seq_start = sub_start * 3 + frame
                protein = original[sub_start : sub_end + 1]
            else:
                protein = longest_sub
            seq_end = seq_start + len(protein) * 3 - 1

        elif mode in ("non-coding", "none"):
            pass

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
