"""Reagent database model for ReagentVault.

Role: persistence for the core reagent record, including its general
properties, and for the linked chemical safety records via relationships.

Direction of control: the class maps onto the ``reagent`` table; services and
API layers read and write instances through it.

Known gaps: associations and vector/insert specific sub-typing are not
modelled yet; the generic reagent record carries general properties as an
opaque JSON object for now. Sequences are owned through the ``Sequence``
model, features through it, and the oligo profile through the ``Oligo`` model.
"""

from datetime import datetime, timezone

from ..db import db


class Reagent(db.Model):
    """A laboratory reagent, optionally of a known ReagentType."""

    __tablename__ = "reagent"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    name = db.Column(db.String(255), nullable=False, index=True)
    # Owning project. Nullable only so a database can exist before a project
    # does; the services assign the default project when none is given.
    project_id = db.Column(db.Integer, db.ForeignKey("project.id"), nullable=True, index=True)
    reagent_type_id = db.Column(db.Integer, db.ForeignKey("reagent_type.id"), nullable=True, index=True)
    status = db.Column(db.String(32), nullable=False, default="ACTIVE")
    description = db.Column(db.Text, nullable=True)
    source = db.Column(db.String(255), nullable=True)
    restrictions = db.Column(db.Text, nullable=True)
    properties_json = db.Column(db.JSON, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    project = db.relationship("Project", back_populates="reagents")
    reagent_type = db.relationship("ReagentType", back_populates="reagents")
    chemicals = db.relationship("Chemical", back_populates="reagent", cascade="all, delete-orphan")
    sequences = db.relationship("Sequence", back_populates="reagent", cascade="all, delete-orphan")
    oligo = db.relationship("Oligo", back_populates="reagent", uselist=False, cascade="all, delete-orphan")
    preps = db.relationship("Prep", back_populates="reagent")

    def __repr__(self) -> str:
        """Return a human readable representation of this reagent."""
        return f"<Reagent id={self.id} name={self.name}>"

    def to_dict(self) -> dict:
        """Serialize this reagent to a JSON compatible dictionary.

        :return: dictionary with the scalar fields of the reagent record.
            The owning reagent type is reduced to its identifier. Datetimes are
            ISO-8601 formatted strings.
        :failure: none.
        """
        return {
            "id": self.id,
            "name": self.name,
            "project_id": self.project_id,
            "reagent_type_id": self.reagent_type_id,
            "status": self.status,
            "description": self.description,
            "source": self.source,
            "restrictions": self.restrictions,
            "properties": self.properties_json,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
