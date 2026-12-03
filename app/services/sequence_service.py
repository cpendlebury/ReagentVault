# ReagentVault sequence service.
#
# Role: computes the sequence properties that OpenFreezer calculated over DNA
# reagents and vectors: nucleotide squeezing, GC content, molecular weight,
# melting temperature, and reverse complement.
#
# Direction of control: the service exposes pure functions over sequence
# strings; no database state is consulted.
#
# Known gaps: only the DNA calculations of the legacy DNAHandler are ported;
# RNA calculations, degeneracy handling, and the vector construction helpers
# are pending.

from Bio.Seq import Seq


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
