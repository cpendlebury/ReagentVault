"""Location domain service for ReagentVault.

Role: implements the storage location business rules behind the JSON API,
covering creation and maintenance of reagent containers, wells, and prep
records.

Direction of control: services validate input, orchestrate model objects
within a database session, and commit; API layers translate outcomes into
HTTP responses.

Known gaps: no multi-user or laboratory scoping is applied yet, and no audit
trail is written; operations assume a single operator session.
"""

from datetime import datetime, timezone

from ..db import db
from ..models import Container, Prep, Reagent, Well
from .access_service import default_project_id


class LocationService:
    """Coordinates the reagent storage location use cases exposed by the JSON API."""

    # ------------------------------------------------------------------
    # Container operations
    # ------------------------------------------------------------------

    def create_container(
        self,
        container_type: str,
        size: str | None = None,
        rows: int | None = None,
        cols: int | None = None,
        num_wells: int | None = None,
        name: str | None = None,
        description: str | None = None,
        status: str = "ACTIVE",
        properties: dict | None = None,
        project_id: int | None = None,
    ):
        """Create a new reagent storage container.

        :param container_type: container type; must not be blank.
        :param size: optional human readable size label, such as "96-well plate".
        :param rows: optional number of well rows; when paired with cols the
            well count is derived.
        :param cols: optional number of well columns; when paired with rows the
            well count is derived.
        :param num_wells: optional explicit well count; derived from rows and
            cols when both are supplied.
        :param name: optional human readable container name.
        :param description: optional free text description.
        :param status: lifecycle status; defaults to ACTIVE.
        :param properties: optional general properties mapping.
        :param project_id: owning project; the default project is used when
            absent, so records written by older callers stay scoped.
        :return: the persisted Container.
        :failure: raises ValueError when the type is blank, oversized, or
            otherwise invalid.
        """
        clean_type = (container_type or "").strip()
        if not clean_type:
            raise ValueError("Container type must not be blank.")
        if len(clean_type) > 128:
            raise ValueError("Container type must not exceed 128 characters.")
        if rows is not None and rows < 1:
            raise ValueError("Container rows must be a positive integer.")
        if cols is not None and cols < 1:
            raise ValueError("Container cols must be a positive integer.")

        derived_num_wells = rows * cols if rows is not None and cols is not None else None
        resolved_num_wells = derived_num_wells if derived_num_wells is not None else num_wells

        container = Container(
            project_id=project_id if project_id is not None else default_project_id(),
            type=clean_type,
            size=size,
            rows=rows,
            cols=cols,
            num_wells=resolved_num_wells,
            name=name,
            description=description,
            status=status,
            properties_json=properties,
        )
        db.session.add(container)
        db.session.commit()
        db.session.refresh(container)
        return container

    @staticmethod
    def _container_query(project_id: int | None = None):
        """Build the container query shared by list and count.

        :param project_id: optional owning project filter; no filter when None.
        :return: the filtered SQLAlchemy query.
        """
        stmt = db.session.query(Container)
        if project_id is not None:
            stmt = stmt.filter(Container.project_id == project_id)
        return stmt

    def list_containers(
        self,
        limit: int | None = None,
        offset: int | None = None,
        project_id: int | None = None,
    ) -> list:
        """List containers ordered by identifier.

        :param limit: optional maximum number of rows.
        :param offset: optional number of rows to skip.
        :param project_id: optional owning project filter; no filter when None.
        :return: list of Container objects; empty when none are stored.
        """
        stmt = self._container_query(project_id).order_by(Container.id)
        if offset is not None:
            stmt = stmt.offset(offset)
        if limit is not None:
            stmt = stmt.limit(limit)
        return stmt.all()

    def count_containers(self, project_id: int | None = None) -> int:
        """Count containers.

        :param project_id: optional owning project filter; no filter when None.
        :return: number of matching containers.
        """
        return self._container_query(project_id).count()

    def get_container(self, container_id: int):
        """Fetch a container by its identifier.

        :param container_id: container database identifier.
        :return: matching Container or None when absent.
        """
        return db.session.get(Container, container_id)

    def update_container(self, container_id: int, updates: dict):
        """Apply a partial update to a container.

        :param container_id: identifier of the container to update.
        :param updates: mapping of field names to replacement values; supported
            keys are type, size, rows, cols, num_wells, name, description and
            status.
        :return: updated Container or None when the container is absent.
        :failure: raises ValueError when a supplied type is invalid.
        """
        container = self.get_container(container_id)
        if container is None:
            return None

        if "type" in updates:
            new_type = str(updates["type"]).strip()
            if not new_type:
                raise ValueError("Container type must not be blank.")
            if len(new_type) > 128:
                raise ValueError("Container type must not exceed 128 characters.")
            container.type = new_type

        for key in ("size", "rows", "cols", "num_wells", "name", "description", "status", "properties"):
            if key in updates:
                setattr(container, f"{key}_json" if key == "properties" else key, updates[key])

        if "rows" in updates or "cols" in updates:
            new_rows = updates.get("rows")
            new_cols = updates.get("cols")
            if new_rows and new_cols:
                container.num_wells = int(new_rows) * int(new_cols)

        container.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        db.session.refresh(container)
        return container

    def delete_container(self, container_id: int) -> bool:
        """Delete a container that no longer holds wells.

        :param container_id: identifier of the container to delete.
        :return: True when deleted, False when the container was absent.
        :failure: raises ValueError when wells still reference the container.
        """
        container = self.get_container(container_id)
        if container is None:
            return False

        holding_wells = db.session.query(Well).filter(Well.container_id == container.id).first()
        if holding_wells is not None:
            raise ValueError(f"Container {container.name or container.id} still holds wells; remove them first.")

        db.session.delete(container)
        db.session.commit()
        return True

    # ------------------------------------------------------------------
    # Well operations
    # ------------------------------------------------------------------

    @staticmethod
    def _row_char(row_num: int) -> str:
        """Convert a one based row number to an alphabetic row label.

        :param row_num: one based row number within a container.
        :return: row label such as "A" for row 1 or "AA" for row 27.
        """
        label = ""
        remaining = row_num
        while remaining > 0:
            remaining, offset = divmod(remaining - 1, 26)
            label = chr(ord("A") + offset) + label
        return label

    def create_well(self, container_id: int, row_num: int, col: int):
        """Create a well within a container.

        :param container_id: identifier of the owning container.
        :param row_num: one based zero free row number within the container.
        :param col: one based column number within the container.
        :return: the persisted Well or None when the container is absent.
        :failure: raises ValueError when the coordinates are invalid or a well
            already exists at those coordinates.
        """
        container = self.get_container(container_id)
        if container is None:
            return None

        if row_num < 1:
            raise ValueError("Well row_num must be a positive integer.")
        if col < 1:
            raise ValueError("Well col must be a positive integer.")

        existing = (
            db.session.query(Well)
            .filter(Well.container_id == container_id, Well.row_num == row_num, Well.col == col)
            .first()
        )
        if existing is not None:
            raise ValueError(f"Well {self._row_char(row_num)}{col} already exists in container {container_id}.")

        well = Well(container_id=container_id, row_num=row_num, row_char=self._row_char(row_num), col=col)
        db.session.add(well)
        db.session.commit()
        db.session.refresh(well)
        return well

    def list_wells(self, container_id: int | None = None) -> list:
        """List wells, optionally filtered by owning container.

        :param container_id: optional container identifier filter.
        :return: list of Well objects; empty when nothing matches.
        """
        stmt = db.session.query(Well)
        if container_id is not None:
            stmt = stmt.filter(Well.container_id == container_id)
        return stmt.order_by(Well.id).all()

    def get_well(self, well_id: int):
        """Fetch a well by its identifier.

        :param well_id: well database identifier.
        :return: matching Well or None when absent.
        """
        return db.session.get(Well, well_id)

    def delete_well(self, well_id: int) -> bool:
        """Delete a well record.

        :param well_id: identifier of the well to delete.
        :return: True when deleted, False when the well was absent.
        """
        well = db.session.get(Well, well_id)
        if well is None:
            return False

        db.session.delete(well)
        db.session.commit()
        return True

    # ------------------------------------------------------------------
    # Prep operations
    # ------------------------------------------------------------------

    def create_prep(
        self,
        name: str,
        reagent_id: int | None = None,
        well_id: int | None = None,
        status: str = "ACTIVE",
        properties: dict | None = None,
        project_id: int | None = None,
    ) -> Prep | None:
        """Create a preparation record.

        :param name: prep name; must not be blank.
        :param reagent_id: optional identifier of the prep's reagent.
        :param well_id: optional identifier of the prep's well location.
        :param status: lifecycle status; defaults to ACTIVE.
        :param properties: optional general properties mapping.
        :param project_id: owning project; the default project is used when
            absent. The web layer passes the active project.
        :return: the persisted Prep or None when a referenced owner is absent.
        :failure: raises ValueError when the name is invalid or a referenced
            reagent or well does not exist.
        """
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Prep name must not be blank.")
        if len(clean_name) > 255:
            raise ValueError("Prep name must not exceed 255 characters.")

        if reagent_id is not None and self.get_reagent(reagent_id) is None:
            return None
        if well_id is not None and db.session.get(Well, well_id) is None:
            return None

        prep = Prep(
            project_id=project_id if project_id is not None else default_project_id(),
            name=clean_name,
            reagent_id=reagent_id,
            well_id=well_id,
            status=status,
            properties_json=properties,
        )
        db.session.add(prep)
        db.session.commit()
        db.session.refresh(prep)
        return prep

    @staticmethod
    def _prep_query(
        reagent_id: int | None = None,
        well_id: int | None = None,
        project_id: int | None = None,
    ):
        """Build the prep query shared by list and count.

        :param reagent_id: optional reagent identifier filter.
        :param well_id: optional well identifier filter.
        :param project_id: optional owning project filter; no filter when None.
        :return: the filtered SQLAlchemy query.
        """
        stmt = db.session.query(Prep)
        if reagent_id is not None:
            stmt = stmt.filter(Prep.reagent_id == reagent_id)
        if well_id is not None:
            stmt = stmt.filter(Prep.well_id == well_id)
        if project_id is not None:
            stmt = stmt.filter(Prep.project_id == project_id)
        return stmt

    def list_preps(
        self,
        reagent_id: int | None = None,
        well_id: int | None = None,
        limit: int | None = None,
        offset: int | None = None,
        project_id: int | None = None,
    ) -> list:
        """List prep records, optionally filtered by reagent, well, or project.

        :param reagent_id: optional reagent identifier filter.
        :param well_id: optional well identifier filter.
        :param limit: optional maximum number of rows.
        :param offset: optional number of rows to skip.
        :param project_id: optional owning project filter; no filter when None.
        :return: list of Prep objects ordered by id; empty when nothing
            matches.
        """
        stmt = self._prep_query(reagent_id, well_id, project_id).order_by(Prep.id)
        if offset is not None:
            stmt = stmt.offset(offset)
        if limit is not None:
            stmt = stmt.limit(limit)
        return stmt.all()

    def count_preps(
        self,
        reagent_id: int | None = None,
        well_id: int | None = None,
        project_id: int | None = None,
    ) -> int:
        """Count prep records matching the list filters.

        :param reagent_id: optional reagent identifier filter.
        :param well_id: optional well identifier filter.
        :param project_id: optional owning project filter; no filter when None.
        :return: number of matching preps.
        """
        return self._prep_query(reagent_id, well_id, project_id).count()

    def get_prep(self, prep_id: int) -> Prep | None:
        """Fetch a prep record by its identifier.

        :param prep_id: prep database identifier.
        :return: matching Prep or None when absent.
        """
        return db.session.get(Prep, prep_id)

    def update_prep(self, prep_id: int, updates: dict) -> Prep | None:
        """Apply a partial update to a prep record.

        :param prep_id: identifier of the prep to update.
        :param updates: mapping of field names to replacement values; supported
            keys are name, reagent_id, well_id, status and properties.
        :return: updated Prep or None when the prep is absent.
        :failure: raises ValueError when supplied references or names are
            invalid.
        """
        prep = self.get_prep(prep_id)
        if prep is None:
            return None

        if "name" in updates:
            clean_name = str(updates["name"]).strip()
            if not clean_name:
                raise ValueError("Prep name must not be blank.")
            if len(clean_name) > 255:
                raise ValueError("Prep name must not exceed 255 characters.")
            prep.name = clean_name

        for key in ("reagent_id", "well_id", "status", "properties"):
            if key in updates:
                setattr(prep, f"{key}_json" if key == "properties" else key, updates[key])

        prep.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        db.session.refresh(prep)
        return prep

    def delete_prep(self, prep_id: int) -> bool:
        """Delete a prep record.

        :param prep_id: identifier of the prep to delete.
        :return: True when deleted, False when the prep was absent.
        """
        prep = self.get_prep(prep_id)
        if prep is None:
            return False

        db.session.delete(prep)
        db.session.commit()
        return True

    # ------------------------------------------------------------------
    # Shared helpers
    # ------------------------------------------------------------------

    def get_reagent(self, reagent_id: int):
        """Fetch a reagent by its identifier.

        :param reagent_id: reagent database identifier.
        :return: matching Reagent or None when absent.
        """
        return db.session.get(Reagent, reagent_id)
