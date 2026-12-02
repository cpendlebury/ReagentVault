"""ReagentType database model for ReagentVault.

Role: persistence for the OpenFreezer reagent type taxonomy (Vector, Insert,
Oligo, CellLine, and user-defined types) together with its lifecycle state.

Direction of control: the class maps onto the ``reagent_type`` table; services
and API layers read and write instances through it.

Known gaps: type specific attribute schemas (the OpenFreezer property
taxonomy) are not modelled yet; only the type record itself is persisted.
"""

from datetime import datetime, timezone

from ..db import db


class ReagentType(db.Model):
    """A named kind of laboratory reagent, such as Vector or Custom-7."""

    __tablename__ = "reagent_type"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    name = db.Column(db.String(128), nullable=False, unique=True, index=True)
    description = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(32), nullable=False, default="ACTIVE")
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    reagents = db.relationship("Reagent", back_populates="reagent_type")

    def __repr__(self) -> str:
        """Return a human readable representation of this reagent type."""
        return f"<ReagentType id={self.id} name={self.name}>"

    def to_dict(self) -> dict:
        """Serialize this reagent type to a JSON compatible dictionary.

        :return: dictionary with the fields id, name, description, status,
            created_at and updated_at; datetimes are ISO-8601 formatted strings.
        :failure: none.
        """
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
