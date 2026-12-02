"""Well database model for ReagentVault.

Role: persistence for the individual sample wells within a storage
container, identified by one based row number and column.

Direction of control: the class maps onto the ``well`` table; services and API
layers read and write instances through it.

Known gaps: multi character row labels beyond Z are supported by the row label
helper, but plate layouts with such rows are not yet exercised.
"""

from ..db import db


class Well(db.Model):
    """A single sample well within a container."""

    __tablename__ = "well"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    container_id = db.Column(db.Integer, db.ForeignKey("container.id"), nullable=False, index=True)
    row_num = db.Column(db.Integer, nullable=False)
    row_char = db.Column(db.String(8), nullable=False)
    col = db.Column(db.Integer, nullable=False)

    container = db.relationship("Container", back_populates="wells")
    preps = db.relationship("Prep", back_populates="well")

    def __repr__(self) -> str:
        """Return a human readable representation of this well."""
        return f"<Well id={self.id} container_id={self.container_id} row={self.row_char}{self.col}>"

    def to_dict(self) -> dict:
        """Serialize this well to a JSON compatible dictionary.

        :return: dictionary with the well fields; the owning container is
            referenced by identifier.
        :failure: none.
        """
        return {
            "id": self.id,
            "container_id": self.container_id,
            "row_num": self.row_num,
            "row_char": self.row_char,
            "col": self.col,
        }
