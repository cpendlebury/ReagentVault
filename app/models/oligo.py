"""Oligo profile database model for ReagentVault.

Role: persistence for the oligo-specific classification of a reagent: its
legacy display code, its protocol (for example "sequencing"), and its oligo
type. The oligo's DNA itself is a ``Sequence`` row owned by the same reagent.

Direction of control: the class maps onto the ``oligo`` table; services and
API layers read and write instances through it.

Known gaps: oligo modifications and purification fields are not modelled; they
can be added to this profile when the lab needs them.
"""

from datetime import datetime, timezone

from ..db import db


class Oligo(db.Model):
    """The oligo profile of one reagent."""

    __tablename__ = "oligo"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    # One profile per reagent. The unique constraint also serves the lookup
    # by reagent.
    reagent_id = db.Column(db.Integer, db.ForeignKey("reagent.id"), nullable=False, unique=True)
    # Legacy display identifier such as "O123". Nullable for oligos created
    # without one; the mapping output falls back to "O" plus the reagent id.
    code = db.Column(db.String(64), nullable=True, unique=True)
    # Protocol classification, "sequencing" for oligos used as sequencing
    # primers. Indexed because the primer map selects on it.
    protocol = db.Column(db.String(64), nullable=False, default="", index=True)
    oligo_type = db.Column(db.String(64), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    reagent = db.relationship("Reagent", back_populates="oligo")

    def __repr__(self) -> str:
        """Return a human readable representation of this oligo profile."""
        return f"<Oligo id={self.id} reagent_id={self.reagent_id} code={self.code}>"

    def to_dict(self) -> dict:
        """Serialize this oligo profile to a JSON compatible dictionary.

        :return: dictionary with the profile fields; the owning reagent and
            the derived display code are included. Datetimes are ISO-8601
            formatted strings.
        :failure: none.
        """
        return {
            "id": self.id,
            "reagent_id": self.reagent_id,
            "code": self.code,
            "display_code": self.code or f"O{self.reagent_id}",
            "protocol": self.protocol,
            "oligo_type": self.oligo_type,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
