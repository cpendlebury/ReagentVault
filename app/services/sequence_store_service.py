"""Sequence store service for ReagentVault.

Role: persists the DNA, RNA, and protein sequences owned by a reagent, and
turns stored sequence text into the properties and value objects that the pure
``SequenceService`` computes.

Direction of control: the JSON API parses requests and calls this service;
this service validates input, reads and writes ``Sequence`` rows through the
SQLAlchemy session, and delegates every calculation to ``SequenceService``,
which stays pure and database free.

Known gaps: sequence features, vector assembly, exports, and oligo profiles are
not stored yet; each arrives in a later change. No audit trail is written, and
updates replace the stored sequence text in place.
"""

from datetime import datetime, timezone

from ..db import db
from ..models import Reagent, Sequence
from .sequence_service import SequenceService

# The sequence types the store accepts. They mirror the legacy
# Sequences_tbl.seqTypeID values (1 DNA, 2 protein, 3 RNA), but are stored as
# readable names.
SEQUENCE_TYPES = ("DNA", "RNA", "PROTEIN")

# Full IUPAC alphabets. DNA keeps T and RNA keeps U, so pasting an RNA
# sequence into a DNA record is refused at storage time rather than failing
# later in a calculation. Ambiguity codes are accepted here; the calculation
# functions decide which of them they can handle.
_DNA_ALPHABET = set("ACGTRYSWKMBDHVN")
_RNA_ALPHABET = set("ACGURYSWKMBDHVN")
_PROTEIN_ALPHABET = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ*")

_ALPHABET_HINTS = {
    "DNA": "A, C, G, T and the IUPAC ambiguity codes R, Y, S, W, K, M, B, D, H, V, N",
    "RNA": "A, C, G, U and the IUPAC ambiguity codes R, Y, S, W, K, M, B, D, H, V, N",
    "PROTEIN": "the amino acid letters A-Z and the stop symbol *",
}

_ALPHABETS = {
    "DNA": _DNA_ALPHABET,
    "RNA": _RNA_ALPHABET,
    "PROTEIN": _PROTEIN_ALPHABET,
}

# Minimum length for the nearest-neighbour melting temperature. Biopython
# returns meaningless values below this length, so the properties response
# omits tm_nn for short oligos instead of refusing the whole response.
_MIN_TM_NN_LENGTH = 8


class SequenceStoreService:
    """Coordinates stored sequences and their computed properties."""

    # ------------------------------------------------------------------
    # Validation helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _clean_type(sequence_type) -> str:
        """Normalize and validate a sequence type.

        :param sequence_type: type name, case insensitive.
        :return: one of DNA, RNA, or PROTEIN.
        :failure: raises ValueError when the type is missing or unknown.
        """
        cleaned = str(sequence_type or "").strip().upper()
        if cleaned not in SEQUENCE_TYPES:
            raise ValueError("Sequence type must be one of DNA, RNA, or PROTEIN.")
        return cleaned

    @staticmethod
    def _clean_role(role) -> str:
        """Normalize and validate the role of a sequence.

        :param role: legacy property name, such as "sequence" or "cdna insert";
            None or blank selects the default "sequence".
        :return: the trimmed role.
        :failure: raises ValueError when the role is longer than 64 characters.
        """
        cleaned = str(role if role is not None else "sequence").strip() or "sequence"
        if len(cleaned) > 64:
            raise ValueError("Sequence role must not exceed 64 characters.")
        return cleaned

    @staticmethod
    def _clean_sequence(sequence, sequence_type: str) -> str:
        """Normalize and validate sequence text for its type.

        Whitespace is removed and the text is upper cased. Every remaining
        character must belong to the full IUPAC alphabet of the type.

        :param sequence: sequence text as entered or imported.
        :param sequence_type: one of DNA, RNA, or PROTEIN.
        :return: the normalized sequence.
        :failure: raises ValueError when the sequence is blank or contains a
            character outside the alphabet of its type.
        """
        cleaned = "".join(str(sequence or "").split()).upper()
        if not cleaned:
            raise ValueError("Sequence must not be blank.")

        alphabet = _ALPHABETS[sequence_type]
        for char in cleaned:
            if char not in alphabet:
                hint = " Use sequence type RNA for a sequence containing U." if char == "U" and sequence_type == "DNA" else ""
                hint = " Use sequence type DNA for a sequence containing T." if char == "T" and sequence_type == "RNA" else hint
                raise ValueError(
                    f"Unsupported character '{char}' in {sequence_type} sequence; allowed characters are "
                    f"{_ALPHABET_HINTS[sequence_type]}.{hint}"
                )
        return cleaned

    @staticmethod
    def _clean_frame(frame):
        """Validate a translation frame.

        :param frame: frame number, None, or a JSON value.
        :return: the frame as an integer, or None when not given.
        :failure: raises ValueError when the frame is not an integer from 1 to 3.
        """
        if frame is None:
            return None
        if isinstance(frame, bool) or not isinstance(frame, int) or frame < 1 or frame > 3:
            raise ValueError("Frame must be an integer from 1 to 3.")
        return frame

    @staticmethod
    def _clean_coordinates(start, end):
        """Validate the coordinates of a translated or transcribed window.

        :param start: one based inclusive start, None when not applicable.
        :param end: one based inclusive end, None when not applicable.
        :return: the pair of integers, or (None, None) when both are absent.
        :failure: raises ValueError when only one is given, when either is not
            a positive integer, or when start is greater than end.
        """
        if start is None and end is None:
            return None, None
        for value in (start, end):
            if value is None or isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError("Start and end must be given together as positive integers.")
        if start > end:
            raise ValueError("Start must not be greater than end.")
        return start, end

    def _find_duplicate(self, reagent_id: int, sequence_type: str, role: str, exclude_id: int | None = None):
        """Return an existing sequence with the same owner, type, and role.

        :param reagent_id: owning reagent identifier.
        :param sequence_type: one of DNA, RNA, or PROTEIN.
        :param role: sequence role name.
        :param exclude_id: identifier to leave out of the search, used on
            update so a record does not match itself.
        :return: the duplicate Sequence or None.
        """
        query = db.session.query(Sequence).filter(
            Sequence.reagent_id == reagent_id,
            Sequence.sequence_type == sequence_type,
            Sequence.role == role,
        )
        if exclude_id is not None:
            query = query.filter(Sequence.id != exclude_id)
        return query.first()

    # ------------------------------------------------------------------
    # Reagent lookup
    # ------------------------------------------------------------------

    def get_reagent(self, reagent_id: int):
        """Fetch the reagent that owns a set of sequences.

        :param reagent_id: reagent database identifier.
        :return: the Reagent, or None when absent.
        """
        return db.session.get(Reagent, reagent_id)

    # ------------------------------------------------------------------
    # Sequence operations
    # ------------------------------------------------------------------

    def create_sequence(
        self,
        reagent_id: int,
        sequence,
        sequence_type,
        role=None,
        frame=None,
        start=None,
        end=None,
    ):
        """Create a stored sequence for a reagent.

        :param reagent_id: identifier of the owning reagent.
        :param sequence: sequence text; whitespace is removed.
        :param sequence_type: DNA, RNA, or PROTEIN, case insensitive.
        :param role: optional role name; defaults to "sequence".
        :param frame: optional translation frame, 1 to 3.
        :param start: optional one based inclusive start coordinate.
        :param end: optional one based inclusive end coordinate.
        :return: the persisted Sequence, or None when the reagent is absent.
        :failure: raises ValueError when the type, sequence, role, frame, or
            coordinates are invalid, or when the reagent already has a
            sequence with the same type and role.
        """
        clean_type = self._clean_type(sequence_type)
        clean_role = self._clean_role(role)
        clean_sequence = self._clean_sequence(sequence, clean_type)
        clean_frame = self._clean_frame(frame)
        clean_start, clean_end = self._clean_coordinates(start, end)

        reagent = self.get_reagent(reagent_id)
        if reagent is None:
            return None

        if self._find_duplicate(reagent.id, clean_type, clean_role) is not None:
            raise ValueError(
                f"Reagent {reagent.id} already has a {clean_type} sequence with role '{clean_role}'."
            )

        record = Sequence(
            reagent_id=reagent.id,
            sequence_type=clean_type,
            role=clean_role,
            sequence=clean_sequence,
            frame=clean_frame,
            start=clean_start,
            end=clean_end,
        )
        db.session.add(record)
        db.session.commit()
        db.session.refresh(record)
        return record

    def list_sequences(self, reagent_id: int) -> list:
        """List the sequences of a reagent, ordered by identifier.

        :param reagent_id: owning reagent identifier.
        :return: list of Sequence objects; empty when the reagent has none.
        """
        return (
            db.session.query(Sequence)
            .filter(Sequence.reagent_id == reagent_id)
            .order_by(Sequence.id)
            .all()
        )

    def get_sequence(self, sequence_id: int):
        """Fetch a sequence by its identifier.

        :param sequence_id: sequence database identifier.
        :return: matching Sequence or None when absent.
        """
        return db.session.get(Sequence, sequence_id)

    def update_sequence(self, sequence_id: int, updates: dict):
        """Apply a partial update to a stored sequence.

        :param sequence_id: identifier of the sequence to update.
        :param updates: mapping of field names to replacement values; supported
            keys are sequence, sequence_type, role, frame, start, and end.
        :return: the updated Sequence, or None when the sequence is absent.
        :failure: raises ValueError when a replacement is invalid or would
            duplicate the type and role of another sequence of the reagent.
        """
        record = self.get_sequence(sequence_id)
        if record is None:
            return None

        new_type = self._clean_type(updates["sequence_type"]) if "sequence_type" in updates else record.sequence_type
        new_role = self._clean_role(updates["role"]) if "role" in updates else record.role
        new_sequence = (
            self._clean_sequence(updates.get("sequence", record.sequence), new_type)
            if "sequence" in updates or "sequence_type" in updates
            else record.sequence
        )

        if self._find_duplicate(record.reagent_id, new_type, new_role, exclude_id=record.id) is not None:
            raise ValueError(
                f"Reagent {record.reagent_id} already has a {new_type} sequence with role '{new_role}'."
            )

        record.sequence_type = new_type
        record.role = new_role
        record.sequence = new_sequence

        if "frame" in updates:
            record.frame = self._clean_frame(updates["frame"])
        if "start" in updates or "end" in updates:
            start = updates["start"] if "start" in updates else record.start
            end = updates["end"] if "end" in updates else record.end
            record.start, record.end = self._clean_coordinates(start, end)

        record.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        db.session.refresh(record)
        return record

    def delete_sequence(self, sequence_id: int) -> bool:
        """Delete a stored sequence.

        :param sequence_id: identifier of the sequence to delete.
        :return: True when deleted, False when the sequence was absent.
        """
        record = self.get_sequence(sequence_id)
        if record is None:
            return False

        db.session.delete(record)
        db.session.commit()
        return True

    # ------------------------------------------------------------------
    # Computed properties
    # ------------------------------------------------------------------

    def sequence_properties(self, sequence_id: int):
        """Compute the properties of a stored sequence with SequenceService.

        The response depends on the sequence type. DNA reports its GC content,
        molecular weight, legacy melting temperature, nearest-neighbour
        melting temperature when it is at least eight bases long, and reverse
        complement. RNA reports GC content, uridine content, molecular weight,
        and reverse complement. Protein reports its peptide mass.

        :param sequence_id: identifier of the stored sequence.
        :return: dictionary with the record identifiers, the sequence type and
            role, the length, and the computed properties; None when the
            sequence is absent.
        :failure: raises ValueError when a calculation refuses the sequence,
            for example because it contains an ambiguous base in a mass, GC,
            or melting temperature calculation. The message names the
            calculation's reason.
        """
        record = self.get_sequence(sequence_id)
        if record is None:
            return None

        text = record.sequence
        properties: dict = {}

        try:
            if record.sequence_type == "DNA":
                properties["gc"] = SequenceService.calculate_gc(text)
                properties["mw"] = SequenceService.calculate_mw(text)
                properties["tm"] = SequenceService.calculate_tm(text)
                if len(text) >= _MIN_TM_NN_LENGTH:
                    properties["tm_nn"] = SequenceService.calculate_tm_nn(text)
                properties["reverse_complement"] = SequenceService.reverse_complement(text)
            elif record.sequence_type == "RNA":
                properties["gc"] = SequenceService.calculate_gc_rna(text)
                properties["uridine"] = SequenceService.calculate_uridine_content_rna(text)
                properties["mw"] = SequenceService.calculate_mw_rna(text)
                properties["reverse_complement"] = SequenceService.reverse_complement_rna(text)
            else:
                properties["peptide_mass"] = SequenceService.calculate_peptide_mass(text)
        except ValueError as error:
            raise ValueError(f"Properties for sequence {sequence_id} could not be calculated: {error}") from error

        return {
            "id": record.id,
            "reagent_id": record.reagent_id,
            "sequence_type": record.sequence_type,
            "role": record.role,
            "length": len(text),
            "properties": properties,
        }
