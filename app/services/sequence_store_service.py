"""Sequence store service for ReagentVault.

Role: persists the DNA, RNA, and protein sequences owned by a reagent, and
turns stored sequence text into the properties and value objects that the pure
``SequenceService`` computes.

Direction of control: the JSON API parses requests and calls this service;
this service validates input, reads and writes ``Sequence`` rows through the
SQLAlchemy session, and delegates every calculation to ``SequenceService``,
which stays pure and database free.

Known gaps: oligo profiles are not stored yet; they arrive in a later change.
Assembly reads stored inputs and returns a preview, which is not persisted.
Exports are read-only text, not stored files. Feature types are limited to the
legacy taxonomy. No audit trail is written, and updates replace stored text in
place.
"""

from datetime import datetime, timezone

from ..db import db
from ..models import Reagent, Sequence, SequenceFeatureRecord
from .sequence_service import (
    DNA_FEATURE_TYPES,
    PROTEIN_FEATURE_TYPES,
    RNA_FEATURE_TYPES,
    SequenceFeature,
    SequenceService,
)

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

# Feature taxonomy per sequence type, from the legacy sequence classes. The
# RNA list is empty in the legacy code, so RNA features are refused until a
# taxonomy is defined. Cloning sites and linkers are feature types, not
# separate tables.
_FEATURE_TYPES = {
    "DNA": DNA_FEATURE_TYPES,
    "RNA": RNA_FEATURE_TYPES,
    "PROTEIN": PROTEIN_FEATURE_TYPES,
}

# Feature types that feed vector assembly. Cloning sites name the enzyme and
# linkers carry the linker sequence in the feature name.
_FIVE_PRIME_SITE = "5' Cloning Site"
_THREE_PRIME_SITE = "3' Cloning Site"
_FIVE_PRIME_LINKER = "5' Linker"
_THREE_PRIME_LINKER = "3' Linker"

# Assembly strategies exposed by the service, mapped to the pure construction
# routines they select.
_ASSEMBLY_STRATEGIES = ("recombination", "non-recombinant", "hybrid")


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

    # ------------------------------------------------------------------
    # Feature operations
    # ------------------------------------------------------------------

    @staticmethod
    def _clean_feature_type(feature_type, sequence_type: str) -> str:
        """Validate a feature type against the taxonomy of its sequence type.

        The match is case insensitive and the canonical taxonomy spelling is
        returned, so stored feature types are consistent.

        :param feature_type: feature type as entered, for example "promoter".
        :param sequence_type: one of DNA, RNA, or PROTEIN.
        :return: the canonical feature type name.
        :failure: raises ValueError when the type is blank, too long, not in
            the taxonomy, or when the sequence type has no taxonomy yet (RNA).
        """
        cleaned = str(feature_type or "").strip()
        if not cleaned:
            raise ValueError("Feature type must not be blank.")
        if len(cleaned) > 128:
            raise ValueError("Feature type must not exceed 128 characters.")

        known_types = _FEATURE_TYPES[sequence_type]
        if not known_types:
            raise ValueError(f"No {sequence_type} feature types are defined yet.")

        for known in known_types:
            if known.lower() == cleaned.lower():
                return known

        raise ValueError(f"Feature type '{cleaned}' is not a known {sequence_type} feature type.")

    @staticmethod
    def _clean_feature_text(value, max_length: int, field_name: str) -> str:
        """Normalize an optional text field of a feature.

        :param value: text value, or None.
        :param max_length: maximum allowed length in characters.
        :param field_name: field name used in the error message.
        :return: the trimmed text, empty when the value is absent.
        :failure: raises ValueError when the text is longer than max_length.
        """
        cleaned = str(value if value is not None else "").strip()
        if len(cleaned) > max_length:
            raise ValueError(f"{field_name} must not exceed {max_length} characters.")
        return cleaned

    @staticmethod
    def _clean_feature_positions(start, end):
        """Validate feature coordinates.

        :param start: one based inclusive start, zero when unresolved, or None.
        :param end: one based inclusive end, zero when unresolved, or None.
        :return: the pair of integers, with None read as zero.
        :failure: raises ValueError when a value is not a non-negative integer,
            when only one of the pair is zero, or when start is greater than end.
        """
        start = 0 if start is None else start
        end = 0 if end is None else end

        for value in (start, end):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError("Feature start and end must be non-negative integers.")

        if (start == 0) != (end == 0):
            raise ValueError("Feature start and end must both be zero or both be positive.")
        if start > end:
            raise ValueError("Feature start must not be greater than end.")
        return start, end

    @staticmethod
    def _clean_direction(direction) -> str:
        """Normalize a feature direction.

        :param direction: "forward", "reverse", or None for the default.
        :return: "forward" or "reverse".
        :failure: raises ValueError for any other value.
        """
        cleaned = str(direction or "forward").strip().lower() or "forward"
        if cleaned not in ("forward", "reverse"):
            raise ValueError("Feature direction must be 'forward' or 'reverse'.")
        return cleaned

    def _find_duplicate_feature(
        self,
        sequence_id: int,
        feature_type: str,
        feature_name: str,
        start: int,
        end: int,
        direction: str,
        descriptor_type: str,
        descriptor_name: str,
        exclude_id: int | None = None,
    ):
        """Return an identical feature on the same sequence, if any.

        :param sequence_id: owning sequence identifier.
        :param feature_type: canonical feature type.
        :param feature_name: feature value.
        :param start: one based inclusive start, or zero.
        :param end: one based inclusive end, or zero.
        :param direction: "forward" or "reverse".
        :param descriptor_type: descriptor category.
        :param descriptor_name: descriptor value.
        :param exclude_id: identifier to leave out, used on update.
        :return: the duplicate SequenceFeatureRecord or None.
        """
        query = db.session.query(SequenceFeatureRecord).filter(
            SequenceFeatureRecord.sequence_id == sequence_id,
            SequenceFeatureRecord.feature_type == feature_type,
            SequenceFeatureRecord.feature_name == feature_name,
            SequenceFeatureRecord.start == start,
            SequenceFeatureRecord.end == end,
            SequenceFeatureRecord.direction == direction,
            SequenceFeatureRecord.descriptor_type == descriptor_type,
            SequenceFeatureRecord.descriptor_name == descriptor_name,
        )
        if exclude_id is not None:
            query = query.filter(SequenceFeatureRecord.id != exclude_id)
        return query.first()

    def create_feature(
        self,
        sequence_id: int,
        feature_type,
        feature_name="",
        start=0,
        end=0,
        direction="forward",
        descriptor_type="",
        descriptor_name="",
    ):
        """Create an annotation on a stored sequence.

        :param sequence_id: identifier of the owning sequence.
        :param feature_type: taxonomy value, matched case insensitively.
        :param feature_name: optional feature value, such as an enzyme name or
            linker sequence.
        :param start: one based inclusive start, or zero when unresolved.
        :param end: one based inclusive end, or zero when unresolved.
        :param direction: "forward" or "reverse".
        :param descriptor_type: optional descriptor category.
        :param descriptor_name: optional descriptor value.
        :return: the persisted SequenceFeatureRecord, or None when the
            sequence is absent.
        :failure: raises ValueError when a field is invalid or the identical
            feature already exists on the sequence.
        """
        sequence = self.get_sequence(sequence_id)
        if sequence is None:
            return None

        clean_type = self._clean_feature_type(feature_type, sequence.sequence_type)
        clean_name = self._clean_feature_text(feature_name, 255, "Feature name")
        clean_start, clean_end = self._clean_feature_positions(start, end)
        clean_direction = self._clean_direction(direction)
        clean_descriptor_type = self._clean_feature_text(descriptor_type, 128, "Descriptor type")
        clean_descriptor_name = self._clean_feature_text(descriptor_name, 255, "Descriptor name")

        if (
            self._find_duplicate_feature(
                sequence.id,
                clean_type,
                clean_name,
                clean_start,
                clean_end,
                clean_direction,
                clean_descriptor_type,
                clean_descriptor_name,
            )
            is not None
        ):
            raise ValueError("The same feature already exists on this sequence.")

        record = SequenceFeatureRecord(
            sequence_id=sequence.id,
            feature_type=clean_type,
            feature_name=clean_name,
            start=clean_start,
            end=clean_end,
            direction=clean_direction,
            descriptor_type=clean_descriptor_type,
            descriptor_name=clean_descriptor_name,
        )
        db.session.add(record)
        db.session.commit()
        db.session.refresh(record)
        return record

    def list_features(self, sequence_id: int) -> list:
        """List the features of a sequence, ordered by start position.

        :param sequence_id: owning sequence identifier.
        :return: list of SequenceFeatureRecord objects; empty when none.
        """
        return (
            db.session.query(SequenceFeatureRecord)
            .filter(SequenceFeatureRecord.sequence_id == sequence_id)
            .order_by(SequenceFeatureRecord.start, SequenceFeatureRecord.id)
            .all()
        )

    def get_feature(self, feature_id: int):
        """Fetch a feature by its identifier.

        :param feature_id: feature database identifier.
        :return: matching SequenceFeatureRecord or None when absent.
        """
        return db.session.get(SequenceFeatureRecord, feature_id)

    def update_feature(self, feature_id: int, updates: dict):
        """Apply a partial update to a feature.

        :param feature_id: identifier of the feature to update.
        :param updates: mapping of field names to replacement values; supported
            keys are feature_type, feature_name, start, end, direction,
            descriptor_type, and descriptor_name.
        :return: the updated SequenceFeatureRecord, or None when absent.
        :failure: raises ValueError when a replacement is invalid or creates a
            duplicate feature on the same sequence.
        """
        record = self.get_feature(feature_id)
        if record is None:
            return None

        sequence_type = record.sequence.sequence_type

        feature_type = (
            self._clean_feature_type(updates["feature_type"], sequence_type)
            if "feature_type" in updates
            else record.feature_type
        )
        feature_name = (
            self._clean_feature_text(updates["feature_name"], 255, "Feature name")
            if "feature_name" in updates
            else record.feature_name
        )
        start = updates["start"] if "start" in updates else record.start
        end = updates["end"] if "end" in updates else record.end
        start, end = self._clean_feature_positions(start, end)
        direction = self._clean_direction(updates["direction"]) if "direction" in updates else record.direction
        descriptor_type = (
            self._clean_feature_text(updates["descriptor_type"], 128, "Descriptor type")
            if "descriptor_type" in updates
            else record.descriptor_type
        )
        descriptor_name = (
            self._clean_feature_text(updates["descriptor_name"], 255, "Descriptor name")
            if "descriptor_name" in updates
            else record.descriptor_name
        )

        if (
            self._find_duplicate_feature(
                record.sequence_id,
                feature_type,
                feature_name,
                start,
                end,
                direction,
                descriptor_type,
                descriptor_name,
                exclude_id=record.id,
            )
            is not None
        ):
            raise ValueError("The same feature already exists on this sequence.")

        record.feature_type = feature_type
        record.feature_name = feature_name
        record.start = start
        record.end = end
        record.direction = direction
        record.descriptor_type = descriptor_type
        record.descriptor_name = descriptor_name
        record.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        db.session.refresh(record)
        return record

    def delete_feature(self, feature_id: int) -> bool:
        """Delete a feature.

        :param feature_id: identifier of the feature to delete.
        :return: True when deleted, False when the feature was absent.
        """
        record = self.get_feature(feature_id)
        if record is None:
            return False

        db.session.delete(record)
        db.session.commit()
        return True

    @staticmethod
    def to_service_feature(feature: SequenceFeatureRecord) -> SequenceFeature:
        """Convert a stored feature to the pure service value object.

        :param feature: stored feature record.
        :return: SequenceFeature with the same type, name, coordinates,
            direction, and descriptor.
        :failure: none.
        """
        return SequenceFeature(
            feature.feature_type,
            feature.feature_name,
            feature.start,
            feature.end,
            feature.direction,
            feature.descriptor_type,
            feature.descriptor_name,
        )

    def service_features(self, sequence_id: int) -> list:
        """Return the features of a sequence as pure service value objects.

        :param sequence_id: owning sequence identifier.
        :return: list of SequenceFeature objects, ordered by start position.
        """
        return [self.to_service_feature(feature) for feature in self.list_features(sequence_id)]

    # ------------------------------------------------------------------
    # Vector assembly inputs
    # ------------------------------------------------------------------

    def get_dna_sequence(self, reagent_id: int, role: str = "sequence") -> Sequence:
        """Fetch the DNA sequence of a reagent by role.

        :param reagent_id: owning reagent identifier.
        :param role: sequence role, "sequence" by default.
        :return: the matching Sequence.
        :failure: raises ValueError when the reagent has no DNA sequence with
            that role.
        """
        record = (
            db.session.query(Sequence)
            .filter(
                Sequence.reagent_id == reagent_id,
                Sequence.sequence_type == "DNA",
                Sequence.role == role,
            )
            .first()
        )
        if record is None:
            raise ValueError(f"Reagent {reagent_id} has no DNA sequence with role '{role}'.")
        return record

    def _single_feature_value(self, sequence_id: int, feature_type: str):
        """Return the value of a feature type that must occur at most once.

        :param sequence_id: owning sequence identifier.
        :param feature_type: canonical feature type to look for.
        :return: the feature name, or None when the feature is absent.
        :failure: raises ValueError when the type occurs more than once, since
            assembly cannot choose between the values.
        """
        matches = [feature for feature in self.list_features(sequence_id) if feature.feature_type == feature_type]
        if len(matches) > 1:
            raise ValueError(
                f"Sequence {sequence_id} has {len(matches)} features of type '{feature_type}'; at most one is allowed."
            )
        return matches[0].feature_name if matches else None

    def assembly_inputs(self, reagent_id: int) -> dict:
        """Collect the stored inputs of a vector assembly.

        The DNA sequence of the reagent supplies the molecule, and its cloning
        site and linker features supply the enzyme names and linker sequences.
        A feature type must occur at most once.

        :param reagent_id: reagent whose DNA sequence and features are read.
        :return: dictionary with the sequence record identifier, the sequence,
            the 5' and 3' cloning site names (None when absent), and the 5' and
            3' linker sequences (empty when absent).
        :failure: raises ValueError when the reagent has no DNA sequence or a
            cloning site or linker type occurs more than once.
        """
        record = self.get_dna_sequence(reagent_id)
        return {
            "reagent_id": reagent_id,
            "sequence_id": record.id,
            "sequence": record.sequence,
            "five_prime_site": self._single_feature_value(record.id, _FIVE_PRIME_SITE),
            "three_prime_site": self._single_feature_value(record.id, _THREE_PRIME_SITE),
            "five_prime_linker": self._single_feature_value(record.id, _FIVE_PRIME_LINKER) or "",
            "three_prime_linker": self._single_feature_value(record.id, _THREE_PRIME_LINKER) or "",
        }

    @staticmethod
    def _site_argument(value):
        """Normalize a cloning site argument from stored data or a request.

        :param value: enzyme name, or a two element list or tuple of enzyme
            names for a hybrid site.
        :return: the enzyme name string, or a tuple of two enzyme names.
        :failure: raises ValueError for an empty value or a malformed pair.
        """
        if isinstance(value, (list, tuple)):
            if len(value) != 2 or not all(str(part or "").strip() for part in value):
                raise ValueError("A hybrid cloning site must be a pair of enzyme names.")
            return tuple(str(part).strip() for part in value)

        cleaned = str(value or "").strip()
        if not cleaned:
            raise ValueError("Cloning site name must not be blank.")
        return cleaned

    def assemble_vector(
        self,
        vector_id: int,
        insert_id: int,
        strategy,
        five_prime_site=None,
        three_prime_site=None,
        five_prime_linker=None,
        three_prime_linker=None,
        reverse_insert=False,
    ) -> dict:
        """Assemble a vector from two stored reagents without persisting it.

        The vector's stored DNA sequence, cloning sites, and linkers are the
        defaults. Explicit site and linker arguments override them. For the
        hybrid strategy a site may be a two element pair (vector side, insert
        side) for the 5' site or (insert side, vector side) for the 3' site.

        :param vector_id: reagent identifier of the parent vector.
        :param insert_id: reagent identifier of the insert.
        :param strategy: "recombination", "non-recombinant", or "hybrid".
        :param five_prime_site: optional 5' site override, a name or a pair.
        :param three_prime_site: optional 3' site override, a name or a pair.
        :param five_prime_linker: optional 5' linker override.
        :param three_prime_linker: optional 3' linker override.
        :param reverse_insert: reverse complement the insert, non-recombinant
            strategy only.
        :return: dictionary with the strategy, the parent and insert
            identifiers, the assembled sequence, and its length.
        :failure: raises ValueError when the strategy is unknown, a reagent
            lacks a DNA sequence, a required site is missing, the insert flag
            is not a boolean, or the construction refuses the molecules.
        """
        if isinstance(insert_id, bool) or not isinstance(insert_id, int):
            raise ValueError("Insert id must be an integer.")
        cleaned_strategy = str(strategy or "").strip().lower()
        if cleaned_strategy not in _ASSEMBLY_STRATEGIES:
            raise ValueError("Assembly strategy must be one of recombination, non-recombinant, or hybrid.")
        if not isinstance(reverse_insert, bool):
            raise ValueError("reverse_insert must be true or false.")

        vector = self.assembly_inputs(vector_id)
        insert = self.get_dna_sequence(insert_id)

        if cleaned_strategy == "recombination":
            assembled = SequenceService.construct_recombination_vector(vector["sequence"], insert.sequence)
        elif cleaned_strategy == "non-recombinant":
            five = self._site_argument(five_prime_site or vector["five_prime_site"])
            three = self._site_argument(three_prime_site or vector["three_prime_site"])
            assembled = SequenceService.construct_non_recombinant_vector(
                vector["sequence"],
                insert.sequence,
                five,
                three,
                reverse_insert,
            )
        else:
            five = self._site_argument(five_prime_site if five_prime_site is not None else vector["five_prime_site"])
            three = self._site_argument(
                three_prime_site if three_prime_site is not None else vector["three_prime_site"]
            )
            five_linker = five_prime_linker if five_prime_linker is not None else vector["five_prime_linker"]
            three_linker = three_prime_linker if three_prime_linker is not None else vector["three_prime_linker"]
            assembled = SequenceService.construct_hybrid_vector(
                vector["sequence"],
                insert.sequence,
                five,
                three,
                str(five_linker or "").strip(),
                str(three_linker or "").strip(),
            )

        return {
            "strategy": cleaned_strategy,
            "vector_id": vector_id,
            "insert_id": insert_id,
            "sequence": assembled,
            "length": len(assembled),
        }

    # ------------------------------------------------------------------
    # Restriction analysis and exports
    # ------------------------------------------------------------------

    def _dna_record(self, sequence_id: int) -> Sequence:
        """Fetch a stored sequence and require it to be DNA.

        :param sequence_id: sequence database identifier.
        :return: the Sequence.
        :failure: raises ValueError when the sequence is absent or is not DNA.
        """
        record = self.get_sequence(sequence_id)
        if record is None:
            raise ValueError(f"Sequence {sequence_id} not found.")
        if record.sequence_type != "DNA":
            raise ValueError("Restriction analysis and GenBank export need a DNA sequence.")
        return record

    def restriction_sites(self, sequence_id: int, enzymes=None, linear: bool = True) -> dict:
        """Return the restriction sites and digest bands of a stored DNA sequence.

        :param sequence_id: sequence database identifier.
        :param enzymes: optional list of enzyme names; the full set when None.
        :param linear: True for a linear molecule, False for a circular one.
        :return: dictionary with the per-enzyme cut positions, the sorted band
            sizes, the topology, and the sequence length.
        :failure: raises ValueError when the sequence is absent or not DNA, or
            when the sequence or an enzyme name is invalid.
        """
        record = self._dna_record(sequence_id)
        sites = SequenceService.find_restriction_sites(record.sequence, linear, enzymes)
        bands = SequenceService.calculate_digest_bands(record.sequence, linear, enzymes)
        return {
            "sites": sites,
            "bands": bands,
            "linear": linear,
            "length": len(record.sequence),
        }

    def restriction_map_report(self, sequence_id: int, enzymes: list[str]) -> str:
        """Return the legacy band report for a stored circular vector.

        :param sequence_id: sequence database identifier.
        :param enzymes: names of the enzymes to digest with; at least one.
        :return: the report text.
        :failure: raises ValueError when the sequence is absent or not DNA, or
            when no enzyme is given.
        """
        record = self._dna_record(sequence_id)
        if not enzymes:
            raise ValueError("At least one enzyme is required for a restriction map.")
        return SequenceService.find_restriction_map_report(str(record.reagent_id), record.sequence, enzymes)

    def restriction_analysis_text(self, sequence_id: int, max_cuts=None) -> str:
        """Return the full legacy restriction analysis of a stored DNA sequence.

        :param sequence_id: sequence database identifier.
        :param max_cuts: optional cap on the number of cuts per listed enzyme.
        :return: the analysis text.
        :failure: raises ValueError when the sequence is absent or not DNA, or
            when max_cuts is below one.
        """
        record = self._dna_record(sequence_id)
        return SequenceService.find_restriction_analysis_text(str(record.reagent_id), record.sequence, max_cuts)

    def genbank_content(self, sequence_id: int) -> str:
        """Return the GenBank text of a stored DNA sequence and its features.

        The reagent name, type, description, and source fill the header. The
        accession is the reagent identifier as a string, because ReagentVault
        has no accession property yet. Insert-specific fields stay empty.

        :param sequence_id: sequence database identifier.
        :return: the GenBank text.
        :failure: raises ValueError when the sequence is absent or not DNA.
        """
        record = self._dna_record(sequence_id)
        reagent = record.reagent
        return SequenceService.find_genbank_content(
            vector_name=reagent.name,
            vector_sequence=record.sequence,
            vector_type=reagent.reagent_type.name if reagent.reagent_type else "",
            vector_description=reagent.description or "",
            vector_comments="",
            vector_source=reagent.source or "",
            accession=str(record.reagent_id),
            features=self.service_features(record.id),
        )

    def fasta_content(self, sequence_id: int) -> str:
        """Return the FASTA text of a stored sequence.

        :param sequence_id: sequence database identifier.
        :return: the FASTA text, or empty content for an unknown export type.
        :failure: raises ValueError when the sequence is absent.
        """
        record = self.get_sequence(sequence_id)
        if record is None:
            raise ValueError(f"Sequence {sequence_id} not found.")

        reagent = record.reagent
        export_type = {"DNA": "DNA", "RNA": "RNA", "PROTEIN": "Protein"}[record.sequence_type]
        return SequenceService.find_fasta_content(
            export_type=export_type,
            identifier=str(record.reagent_id),
            name=reagent.name,
            sequence=record.sequence,
            orf_start=record.start or 0,
            orf_end=record.end or 0,
        )
