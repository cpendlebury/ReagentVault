"""Oligo domain service for ReagentVault.

Role: manages the oligo profiles of reagents and selects the sequencing
oligos that the primer mapping and oligo map need.

Direction of control: the JSON API calls this service; the service validates
input, reads and writes ``Oligo`` rows, uses ``SequenceStoreService`` for the
oligo DNA sequence, and calls the pure ``SequenceService`` routines for the
sequencing primer map and the oligo map drawing.

Known gaps: modifications and purification fields are not modelled. A profile
creation that also stores a new DNA sequence commits the sequence first, so a
database failure in the profile insert leaves the sequence behind; everything
is validated before the first commit to keep that window small.
"""

import io
from datetime import datetime, timezone

from reportlab.pdfgen.canvas import Canvas

from ..db import db
from ..models import Oligo, Reagent, Sequence
from .sequence_service import SequenceService
from .sequence_store_service import SequenceStoreService


class OligoService:
    """Coordinates the oligo profiles of reagents."""

    def get_reagent(self, reagent_id: int):
        """Fetch the reagent that owns an oligo profile.

        :param reagent_id: reagent database identifier.
        :return: the Reagent, or None when absent.
        """
        return db.session.get(Reagent, reagent_id)

    def get_oligo(self, reagent_id: int):
        """Fetch the oligo profile of a reagent.

        :param reagent_id: owning reagent identifier.
        :return: the Oligo profile, or None when the reagent has none.
        """
        return db.session.query(Oligo).filter(Oligo.reagent_id == reagent_id).first()

    def get_oligo_by_id(self, oligo_id: int):
        """Fetch an oligo profile by its own identifier.

        :param oligo_id: profile database identifier.
        :return: matching Oligo, or None when absent.
        """
        return db.session.get(Oligo, oligo_id)

    @staticmethod
    def _oligo_query(protocol: str | None = None, project_id: int | None = None):
        """Build the oligo query shared by list and count.

        :param protocol: optional case-insensitive protocol filter.
        :param project_id: optional owning project filter, applied through the
            oligo's reagent; no filter when None.
        :return: the filtered SQLAlchemy query.
        """
        query = db.session.query(Oligo)
        if project_id is not None:
            query = query.join(Reagent, Oligo.reagent_id == Reagent.id).filter(Reagent.project_id == project_id)
        if protocol:
            query = query.filter(db.func.lower(Oligo.protocol) == protocol.strip().lower())
        return query

    def list_oligos(
        self,
        protocol: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
        project_id: int | None = None,
    ) -> list:
        """List oligo profiles, optionally filtered by protocol or project.

        :param protocol: optional case-insensitive protocol filter, such as
            "sequencing".
        :param limit: optional maximum number of rows.
        :param offset: optional number of rows to skip.
        :param project_id: optional owning project filter; no filter when None.
        :return: list of Oligo profiles ordered by id; empty when none match.
        """
        query = self._oligo_query(protocol, project_id).order_by(Oligo.id)
        if offset is not None:
            query = query.offset(offset)
        if limit is not None:
            query = query.limit(limit)
        return query.all()

    def count_oligos(self, protocol: str | None = None, project_id: int | None = None) -> int:
        """Count oligo profiles matching the filters.

        :param protocol: optional case-insensitive protocol filter.
        :param project_id: optional owning project filter; no filter when None.
        :return: number of matching profiles.
        """
        return self._oligo_query(protocol, project_id).count()

    def _check_code(self, code, exclude_id: int | None = None) -> str | None:
        """Normalize a display code and check that it is unique.

        :param code: display code, or None.
        :param exclude_id: profile identifier to leave out, used on update.
        :return: the trimmed code, or None when absent.
        :failure: raises ValueError when the code is too long or already used.
        """
        cleaned = str(code).strip() if code is not None else None
        if cleaned == "":
            cleaned = None
        if cleaned is not None and len(cleaned) > 64:
            raise ValueError("Oligo code must not exceed 64 characters.")
        if cleaned is not None:
            query = db.session.query(Oligo).filter(Oligo.code == cleaned)
            if exclude_id is not None:
                query = query.filter(Oligo.id != exclude_id)
            if query.first() is not None:
                raise ValueError(f"Oligo code '{cleaned}' is already in use.")
        return cleaned

    @staticmethod
    def _clean_protocol(protocol) -> str:
        """Normalize a protocol name.

        :param protocol: protocol text, or None.
        :return: the trimmed protocol, empty when absent.
        :failure: raises ValueError when it is longer than 64 characters.
        """
        cleaned = str(protocol if protocol is not None else "").strip()
        if len(cleaned) > 64:
            raise ValueError("Oligo protocol must not exceed 64 characters.")
        return cleaned

    @staticmethod
    def _clean_type(oligo_type):
        """Normalize an oligo type name.

        :param oligo_type: type text, or None.
        :return: the trimmed type, or None when absent.
        :failure: raises ValueError when it is longer than 64 characters.
        """
        if oligo_type is None:
            return None
        cleaned = str(oligo_type).strip()
        if len(cleaned) > 64:
            raise ValueError("Oligo type must not exceed 64 characters.")
        return cleaned or None

    def create_oligo(
        self,
        reagent_id: int,
        sequence=None,
        code=None,
        protocol="",
        oligo_type=None,
    ):
        """Create the oligo profile of a reagent, optionally storing its DNA.

        The sequence is stored through the sequence store when it is given.
        When it is omitted, the reagent must already have a DNA sequence with
        role "sequence".

        :param reagent_id: identifier of the oligo reagent.
        :param sequence: optional DNA sequence text of the oligo.
        :param code: optional legacy display code such as "O123".
        :param protocol: protocol classification, "sequencing" for sequencing
            primers.
        :param oligo_type: optional oligo type name.
        :return: the persisted Oligo profile, or None when the reagent is
            absent.
        :failure: raises ValueError when the reagent already has a profile, the
            code is in use, the fields are invalid, or no DNA sequence exists.
        """
        reagent = self.get_reagent(reagent_id)
        if reagent is None:
            return None
        if self.get_oligo(reagent_id) is not None:
            raise ValueError(f"Reagent {reagent_id} already has an oligo profile.")

        clean_code = self._check_code(code)
        clean_protocol = self._clean_protocol(protocol)
        clean_type = self._clean_type(oligo_type)

        store = SequenceStoreService()
        if sequence is not None:
            store.create_sequence(reagent_id, sequence, "DNA", "sequence")
        else:
            # Raises ValueError when there is no DNA sequence yet.
            store.get_dna_sequence(reagent_id)

        profile = Oligo(
            reagent_id=reagent_id,
            code=clean_code,
            protocol=clean_protocol,
            oligo_type=clean_type,
        )
        db.session.add(profile)
        db.session.commit()
        db.session.refresh(profile)
        return profile

    def update_oligo(self, oligo_id: int, updates: dict):
        """Apply a partial update to an oligo profile.

        :param oligo_id: identifier of the profile to update.
        :param updates: mapping of field names to replacement values; supported
            keys are code, protocol, and oligo_type.
        :return: the updated Oligo, or None when absent.
        :failure: raises ValueError when a replacement is invalid or the code
            is already in use.
        """
        profile = self.get_oligo_by_id(oligo_id)
        if profile is None:
            return None

        if "code" in updates:
            profile.code = self._check_code(updates["code"], exclude_id=profile.id)
        if "protocol" in updates:
            profile.protocol = self._clean_protocol(updates["protocol"])
        if "oligo_type" in updates:
            profile.oligo_type = self._clean_type(updates["oligo_type"])

        profile.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        db.session.refresh(profile)
        return profile

    def delete_oligo(self, oligo_id: int) -> bool:
        """Delete an oligo profile. The reagent and its sequence stay.

        :param oligo_id: identifier of the profile to delete.
        :return: True when deleted, False when the profile was absent.
        """
        profile = self.get_oligo_by_id(oligo_id)
        if profile is None:
            return False

        db.session.delete(profile)
        db.session.commit()
        return True

    # ------------------------------------------------------------------
    # Sequencing primer map and oligo map
    # ------------------------------------------------------------------

    def sequencing_oligos(self) -> list[dict]:
        """Return the oligos whose protocol is "sequencing", as mapping input.

        Each entry has the keys the pure primer routines expect: "id",
        "lims_id" (the stored code, or "O" plus the reagent id), "sequence",
        "name", and "status". Oligos without a stored DNA sequence are left
        out, as the legacy database join did.

        :return: list of oligo dictionaries ordered by profile identifier.
        """
        profiles = (
            db.session.query(Oligo)
            .filter(db.func.lower(Oligo.protocol) == "sequencing")
            .order_by(Oligo.id)
            .all()
        )

        oligos = []
        for profile in profiles:
            reagent = profile.reagent
            record = (
                db.session.query(Sequence)
                .filter(
                    Sequence.reagent_id == reagent.id,
                    Sequence.sequence_type == "DNA",
                    Sequence.role == "sequence",
                )
                .first()
            )
            if record is None:
                continue
            oligos.append(
                {
                    "id": reagent.id,
                    "lims_id": profile.code or f"O{reagent.id}",
                    "sequence": record.sequence,
                    "name": reagent.name,
                    "status": reagent.status,
                }
            )
        return oligos

    def _cdna_coordinates(self, sequence_id: int) -> tuple[int, int]:
        """Return the cDNA coordinates of a stored vector sequence.

        :param sequence_id: vector sequence identifier.
        :return: one based inclusive (start, end), or (0, 0) when the sequence
            has no resolved cDNA feature.
        """
        for feature in SequenceStoreService().list_features(sequence_id):
            if (feature.feature_type or "").lower() in ("cdna", "cdna insert") and feature.end > 0:
                return feature.start, feature.end
        return 0, 0

    def sequencing_primer_map(self, vector_id: int):
        """Return the sequencing primer map content for a stored vector.

        :param vector_id: identifier of the vector reagent.
        :return: the map text, or None when the vector is absent.
        :failure: raises ValueError when the vector has no DNA sequence.
        """
        vector = self.get_reagent(vector_id)
        if vector is None:
            return None

        store = SequenceStoreService()
        record = store.get_dna_sequence(vector_id)
        cdna_start, cdna_end = self._cdna_coordinates(record.id)
        return SequenceService.find_sequencing_primer_map(
            str(vector_id),
            record.sequence,
            self.sequencing_oligos(),
            features=store.service_features(record.id),
            cdna_start=cdna_start,
            cdna_end=cdna_end,
        )

    def oligo_map_pdf(self, vector_id: int):
        """Draw the oligo map of a stored vector and return it as PDF bytes.

        :param vector_id: identifier of the vector reagent.
        :return: PDF document bytes, or None when the vector is absent.
        :failure: raises ValueError when the vector has no DNA sequence.
        """
        vector = self.get_reagent(vector_id)
        if vector is None:
            return None

        record = SequenceStoreService().get_dna_sequence(vector_id)
        oligos = self.sequencing_oligos()
        primer_features = SequenceService.find_sequencing_primer_features(record.sequence, oligos)
        prepared = SequenceService.prepare_oligo_map_features(primer_features)
        oligo_names = {oligo["lims_id"]: oligo["name"] for oligo in oligos}

        buffer = io.BytesIO()
        canvas = Canvas(buffer)
        # draw_oligo_map ends the page and saves the canvas itself.
        SequenceService.draw_oligo_map(
            canvas,
            len(record.sequence),
            prepared,
            str(vector_id),
            oligo_names=oligo_names,
        )
        return buffer.getvalue()
