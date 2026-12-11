"""Prep database model for ReagentVault.

Role: persistence for laboratory preparation records that link a reagent to
a storage location such as a well.

Direction of control: the class maps onto the ``prep`` table; services and API
layers read and write instances through it.

Known gaps: the OpenFreezer prep property taxonomy is not modelled yet; general
properties are carried as an opaque JSON object for now.
"""

from datetime import datetime, timezone

from ..db import db


class Prep(db.Model):
    """A preparation record associating a reagent with a location."""

    __tablename__ = "prep"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    # Owning project, as on Reagent: nullable in the schema, always assigned
    # by the services.
    project_id = db.Column(db.Integer, db.ForeignKey("project.id"), nullable=True, index=True)
    name = db.Column(db.String(255), nullable=False)
    reagent_id = db.Column(db.Integer, db.ForeignKey("reagent.id"), nullable=True, index=True)
    well_id = db.Column(db.Integer, db.ForeignKey("well.id"), nullable=True, index=True)
    status = db.Column(db.String(32), nullable=False, default="ACTIVE")
    properties_json = db.Column(db.JSON, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    project = db.relationship("Project", back_populates="preps")
    reagent = db.relationship("Reagent", back_populates="preps")
    well = db.relationship("Well", back_populates="preps")

    def __repr__(self) -> str:
        """Return a human readable representation of this prep record."""
        return f"<Prep id={self.id} name={self.name} reagent_id={self.reagent_id}>"

    def to_dict(self) -> dict:
        """Serialize this prep record to a JSON compatible dictionary.

        :return: dictionary with the prep fields; owner references are reduced
            to identifiers. Datetimes are ISO-8601 formatted strings.
        :failure: none.
        """
        return {
            "id": self.id,
            "project_id": self.project_id,
            "name": self.name,
            "reagent_id": self.reagent_id,
            "well_id": self.well_id,
            "status": self.status,
            "properties": self.properties_json,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
