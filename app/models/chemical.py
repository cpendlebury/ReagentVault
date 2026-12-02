"""Chemical database model for ReagentVault.

Role: persistence for the chemical safety records (CAS number, MSDS, hazard
classification) that are linked to an owning reagent.

Direction of control: the class maps onto the ``chemical`` table; services and
API layers read and write instances through it.

Known gaps: no regulatory reporting logic is applied yet.
"""

from ..db import db


class Chemical(db.Model):
    """A chemical safety record associated with a reagent."""

    __tablename__ = "chemical"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    reagent_id = db.Column(db.Integer, db.ForeignKey("reagent.id"), nullable=False, index=True)
    name = db.Column(db.String(255), nullable=False)
    cas_number = db.Column(db.String(64), nullable=True)
    msds_url = db.Column(db.String(512), nullable=True)
    hazard_class = db.Column(db.String(64), nullable=True)
    notes = db.Column(db.Text, nullable=True)

    reagent = db.relationship("Reagent", back_populates="chemicals")

    def __repr__(self) -> str:
        """Return a human readable representation of this chemical record."""
        return f"<Chemical id={self.id} reagent_id={self.reagent_id} name={self.name}>"

    def to_dict(self) -> dict:
        """Serialize this chemical record to a JSON compatible dictionary.

        :return: dictionary with the chemical fields; the owning reagent is
            referenced by identifier.
        :failure: none.
        """
        return {
            "id": self.id,
            "reagent_id": self.reagent_id,
            "name": self.name,
            "cas_number": self.cas_number,
            "msds_url": self.msds_url,
            "hazard_class": self.hazard_class,
            "notes": self.notes,
        }
