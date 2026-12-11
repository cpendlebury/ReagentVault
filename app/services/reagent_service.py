"""Reagent domain service for ReagentVault.

Role: implements the reagent centric business rules behind the JSON API,
covering creation and maintenance of reagent types, reagents, and chemical
safety records.

Direction of control: services validate input, orchestrate model objects
within a database session, and commit; API layers translate outcomes into
HTTP responses.

Known gaps: no multi-user or laboratory scoping is applied yet, and no audit
trail is written; operations assume a single operator session.
"""

from datetime import datetime, timezone
from urllib.parse import urlparse

from ..db import db
from ..models import Chemical, Reagent, ReagentType
from .access_service import default_project_id


class ReagentService:
    """Coordinates the reagent domain use cases exposed by the JSON API."""

    # ------------------------------------------------------------------
    # Reagent type operations
    # ------------------------------------------------------------------

    def get_reagent_type_by_name(self, name: str) -> ReagentType | None:
        """Fetch a reagent type by its case-insensitive name.

        :param name: reagent type name to look up.
        :return: matching ReagentType or None when no type has that name.
        """
        return (
            db.session.query(ReagentType)
            .filter(db.func.lower(ReagentType.name) == name.strip().lower())
            .first()
        )

    def create_reagent_type(self, name: str, description: str | None = None, status: str = "ACTIVE") -> ReagentType:
        """Create a new reagent type.

        :param name: unique reagent type name; must not be blank.
        :param description: optional human readable type description.
        :param status: lifecycle status; defaults to ACTIVE.
        :return: the persisted ReagentType.
        :failure: raises ValueError when the name is blank, too long, or
            already in use.
        """
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Reagent type name must not be blank.")
        if len(clean_name) > 128:
            raise ValueError("Reagent type name must not exceed 128 characters.")
        if self.get_reagent_type_by_name(clean_name) is not None:
            raise ValueError(f"Reagent type '{clean_name}' already exists.")

        reagent_type = ReagentType(name=clean_name, description=description, status=status)
        db.session.add(reagent_type)
        db.session.commit()
        db.session.refresh(reagent_type)
        return reagent_type

    def list_reagent_types(self) -> list:
        """List all reagent types ordered by identifier.

        :return: list of ReagentType objects; empty when none are stored.
        """
        return db.session.query(ReagentType).order_by(ReagentType.id).all()

    def get_reagent_type(self, reagent_type_id: int) -> ReagentType | None:
        """Fetch a reagent type by its identifier.

        :param reagent_type_id: reagent type database identifier.
        :return: matching ReagentType or None when absent.
        """
        return db.session.get(ReagentType, reagent_type_id)

    def update_reagent_type(self, reagent_type_id: int, updates: dict) -> ReagentType | None:
        """Apply a partial update to a reagent type.

        :param reagent_type_id: identifier of the reagent type to update.
        :param updates: mapping of field names to replacement values; supported
            keys are name, description and status.
        :return: updated ReagentType or None when the type is absent.
        :failure: raises ValueError when a supplied name is blank, too long, or
            already used by another type.
        """
        reagent_type = self.get_reagent_type(reagent_type_id)
        if reagent_type is None:
            return None

        if "name" in updates:
            new_name = str(updates["name"]).strip()
            if not new_name:
                raise ValueError("Reagent type name must not be blank.")
            if len(new_name) > 128:
                raise ValueError("Reagent type name must not exceed 128 characters.")
            existing = self.get_reagent_type_by_name(new_name)
            if existing is not None and existing.id != reagent_type.id:
                raise ValueError(f"Reagent type '{new_name}' already exists.")
            reagent_type.name = new_name

        if "description" in updates:
            reagent_type.description = updates["description"]
        if "status" in updates:
            reagent_type.status = updates["status"]

        reagent_type.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        db.session.refresh(reagent_type)
        return reagent_type

    def delete_reagent_type(self, reagent_type_id: int) -> bool:
        """Delete a reagent type that is not referenced by any reagent.

        :param reagent_type_id: identifier of the reagent type to delete.
        :return: True when deleted, False when the type was absent.
        :failure: raises ValueError when reagents still reference the type.
        """
        reagent_type = self.get_reagent_type(reagent_type_id)
        if reagent_type is None:
            return False

        referencing = (
            db.session.query(Reagent)
            .filter(Reagent.reagent_type_id == reagent_type.id)
            .first()
        )
        if referencing is not None:
            raise ValueError(
                f"Reagent type '{reagent_type.name}' is referenced by reagent "
                f"'{referencing.name}'; reassign or remove the reagent first."
            )

        db.session.delete(reagent_type)
        db.session.commit()
        return True

    # ------------------------------------------------------------------
    # Reagent operations
    # ------------------------------------------------------------------

    def create_reagent(
        self,
        name: str,
        reagent_type_id: int | None = None,
        status: str = "ACTIVE",
        description: str | None = None,
        source: str | None = None,
        restrictions: str | None = None,
        properties: dict | None = None,
        project_id: int | None = None,
    ) -> Reagent:
        """Create a new reagent.

        :param name: reagent name; must not be blank.
        :param reagent_type_id: optional identifier of the parent reagent type.
        :param status: lifecycle status; defaults to ACTIVE.
        :param description: optional free text description.
        :param source: optional reagent source.
        :param restrictions: optional use restrictions text.
        :param properties: optional general properties mapping.
        :param project_id: owning project; the default project is used when
            absent, so records written by older callers stay scoped.
        :return: the persisted Reagent.
        :failure: raises ValueError when the name is invalid or the referenced
            reagent type does not exist.
        """
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Reagent name must not be blank.")
        if len(clean_name) > 255:
            raise ValueError("Reagent name must not exceed 255 characters.")

        reagent_type = None
        if reagent_type_id is not None:
            reagent_type = self.get_reagent_type(reagent_type_id)
            if reagent_type is None:
                raise ValueError(f"Reagent type with id {reagent_type_id} does not exist.")

        reagent = Reagent(
            name=clean_name,
            project_id=project_id if project_id is not None else default_project_id(),
            reagent_type_id=reagent_type.id if reagent_type is not None else None,
            status=status,
            description=description,
            source=source,
            restrictions=restrictions,
            properties_json=properties,
        )
        db.session.add(reagent)
        db.session.commit()
        db.session.refresh(reagent)
        return reagent

    @staticmethod
    def _reagent_query(
        reagent_type_id: int | None = None,
        query: str | None = None,
        project_id: int | None = None,
    ):
        """Build the reagent query shared by list and count.

        :param reagent_type_id: optional reagent type filter.
        :param query: optional case-insensitive substring filter on the name.
        :param project_id: optional owning project filter; no filter when None.
        :return: the filtered SQLAlchemy query.
        """
        stmt = db.session.query(Reagent)
        if reagent_type_id is not None:
            stmt = stmt.filter(Reagent.reagent_type_id == reagent_type_id)
        if query:
            stmt = stmt.filter(db.func.lower(Reagent.name).like(f"%{query.strip().lower()}%"))
        if project_id is not None:
            stmt = stmt.filter(Reagent.project_id == project_id)
        return stmt

    def list_reagents(
        self,
        reagent_type_id: int | None = None,
        query: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
        project_id: int | None = None,
    ) -> list:
        """List reagents, optionally filtered by type, free text, or project.

        :param reagent_type_id: optional reagent type filter.
        :param query: optional case-insensitive substring filter on the name.
        :param limit: optional maximum number of rows.
        :param offset: optional number of rows to skip.
        :param project_id: optional owning project filter; no filter when None.
        :return: list of Reagent objects ordered by id; empty when nothing
            matches.
        """
        stmt = self._reagent_query(reagent_type_id, query, project_id).order_by(Reagent.id)
        if offset is not None:
            stmt = stmt.offset(offset)
        if limit is not None:
            stmt = stmt.limit(limit)
        return stmt.all()

    def count_reagents(
        self,
        reagent_type_id: int | None = None,
        query: str | None = None,
        project_id: int | None = None,
    ) -> int:
        """Count reagents matching the list filters.

        :param reagent_type_id: optional reagent type filter.
        :param query: optional case-insensitive substring filter on the name.
        :param project_id: optional owning project filter; no filter when None.
        :return: number of matching reagents.
        """
        return self._reagent_query(reagent_type_id, query, project_id).count()

    def get_reagent(self, reagent_id: int) -> Reagent | None:
        """Fetch a reagent by its identifier.

        :param reagent_id: reagent database identifier.
        :return: matching Reagent or None when absent.
        """
        return db.session.get(Reagent, reagent_id)

    def update_reagent(self, reagent_id: int, updates: dict) -> Reagent | None:
        """Apply a partial update to a reagent.

        :param reagent_id: identifier of the reagent to update.
        :param updates: mapping of field names to replacement values; supported
            keys are name, reagent_type_id, status, description, source,
            restrictions and properties.
        :return: updated Reagent or None when the reagent is absent.
        :failure: raises ValueError when the supplied name is invalid or the
            supplied reagent type does not exist.
        """
        reagent = self.get_reagent(reagent_id)
        if reagent is None:
            return None

        if "name" in updates:
            clean_name = str(updates["name"]).strip()
            if not clean_name:
                raise ValueError("Reagent name must not be blank.")
            if len(clean_name) > 255:
                raise ValueError("Reagent name must not exceed 255 characters.")
            reagent.name = clean_name

        if "reagent_type_id" in updates:
            new_type_id = updates["reagent_type_id"]
            reagent.reagent_type_id = None
            if new_type_id is not None:
                new_type = self.get_reagent_type(new_type_id)
                if new_type is None:
                    raise ValueError(f"Reagent type with id {new_type_id} does not exist.")
                reagent.reagent_type_id = new_type.id

        for key in ("status", "description", "source", "restrictions", "properties"):
            if key in updates:
                setattr(reagent, f"{key}_json" if key == "properties" else key, updates[key])

        reagent.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        db.session.refresh(reagent)
        return reagent

    def delete_reagent(self, reagent_id: int) -> bool:
        """Delete a reagent and its associated chemical records.

        :param reagent_id: identifier of the reagent to delete.
        :return: True when deleted, False when the reagent was absent.
        """
        reagent = self.get_reagent(reagent_id)
        if reagent is None:
            return False

        chemicals = db.session.query(Chemical).filter(Chemical.reagent_id == reagent.id).all()
        for chemical in chemicals:
            db.session.delete(chemical)

        db.session.delete(reagent)
        db.session.commit()
        return True

    # ------------------------------------------------------------------
    # Chemical operations
    # ------------------------------------------------------------------

    @staticmethod
    def _clean_msds_url(msds_url):
        """Validate an optional MSDS URL.

        Only absolute http and https URLs are accepted, so a stored value can
        never be a ``javascript:`` or ``data:`` link that the UI would render
        as a clickable href.

        :param msds_url: URL text, or None.
        :return: the trimmed URL, or None when empty.
        :failure: raises ValueError when the URL is too long or is not an
            absolute http or https URL.
        """
        cleaned = str(msds_url or "").strip()
        if not cleaned:
            return None
        if len(cleaned) > 512:
            raise ValueError("MSDS URL must not exceed 512 characters.")
        parsed = urlparse(cleaned)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            raise ValueError("MSDS URL must be an absolute http or https URL.")
        return cleaned

    def create_chemical(
        self,
        reagent_id: int,
        name: str,
        cas_number: str | None = None,
        msds_url: str | None = None,
        hazard_class: str | None = None,
        notes: str | None = None,
    ) -> Chemical | None:
        """Create a chemical safety record for a reagent.

        :param reagent_id: identifier of the owning reagent.
        :param name: chemical name; must not be blank.
        :param cas_number: optional CAS registry number.
        :param msds_url: optional safety data sheet URL.
        :param hazard_class: optional hazard classification.
        :param notes: optional free text notes.
        :return: the persisted Chemical or None when the owner reagent is absent.
        :failure: raises ValueError when the chemical name is blank or the
            owning reagent does not exist.
        """
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Chemical name must not be blank.")
        if len(clean_name) > 255:
            raise ValueError("Chemical name must not exceed 255 characters.")

        reagent = self.get_reagent(reagent_id)
        if reagent is None:
            return None

        chemical = Chemical(
            reagent_id=reagent.id,
            name=clean_name,
            cas_number=cas_number,
            msds_url=self._clean_msds_url(msds_url),
            hazard_class=hazard_class,
            notes=notes,
        )
        db.session.add(chemical)
        db.session.commit()
        db.session.refresh(chemical)
        return chemical

    def list_chemicals(self, reagent_id: int | None = None, project_id: int | None = None) -> list:
        """List chemical records, optionally filtered by owner reagent or project.

        :param reagent_id: optional reagent identifier filter.
        :param project_id: optional owning project filter, applied through the
            reagent; no filter when None.
        :return: list of Chemical objects; empty when none match.
        """
        stmt = db.session.query(Chemical)
        if reagent_id is not None:
            stmt = stmt.filter(Chemical.reagent_id == reagent_id)
        if project_id is not None:
            stmt = stmt.join(Reagent, Chemical.reagent_id == Reagent.id).filter(Reagent.project_id == project_id)
        return stmt.order_by(Chemical.id).all()

    def get_chemical(self, chemical_id: int) -> Chemical | None:
        """Fetch a chemical record by its identifier.

        :param chemical_id: chemical database identifier.
        :return: matching Chemical or None when absent.
        """
        return db.session.get(Chemical, chemical_id)

    def update_chemical(self, chemical_id: int, updates: dict) -> Chemical | None:
        """Apply a partial update to a chemical safety record.

        :param chemical_id: identifier of the chemical to update.
        :param updates: mapping of field names to replacement values; supported
            keys are name, cas_number, msds_url, hazard_class and notes.
        :return: updated Chemical or None when the chemical is absent.
        :failure: raises ValueError when a supplied name is blank or longer
            than 255 characters.
        """
        chemical = self.get_chemical(chemical_id)
        if chemical is None:
            return None

        if "name" in updates:
            clean_name = str(updates["name"] or "").strip()
            if not clean_name:
                raise ValueError("Chemical name must not be blank.")
            if len(clean_name) > 255:
                raise ValueError("Chemical name must not exceed 255 characters.")
            chemical.name = clean_name

        for key in ("cas_number", "hazard_class", "notes"):
            if key in updates:
                setattr(chemical, key, updates[key])
        if "msds_url" in updates:
            chemical.msds_url = self._clean_msds_url(updates["msds_url"])

        db.session.commit()
        db.session.refresh(chemical)
        return chemical

    def delete_chemical(self, chemical_id: int) -> bool:
        """Delete a chemical safety record.

        :param chemical_id: identifier of the chemical record to delete.
        :return: True when deleted, False when the chemical was absent.
        """
        chemical = self.get_chemical(chemical_id)
        if chemical is None:
            return False

        db.session.delete(chemical)
        db.session.commit()
        return True
