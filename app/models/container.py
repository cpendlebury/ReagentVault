"""Container database model for ReagentVault.

Role: persistence for laboratory reagent storage containers such as plates,
boxes, and stock vials, including their well geometry and lifecycle state.

Direction of control: the class maps onto the ``container`` table; services and
API layers read and write instances through it.

Known gaps: container specific property schemas are not modelled yet; general
properties are carried as an opaque JSON object for now.
"""

from datetime import datetime, timezone

from ..db import db


class Container(db.Model):
    """A physical reagent storage container, such as a 96-well plate."""

    __tablename__ = "container"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    # Owning project, as on Reagent: nullable in the schema, always assigned
    # by the services.
    project_id = db.Column(db.Integer, db.ForeignKey("project.id"), nullable=True, index=True)
    type = db.Column(db.String(128), nullable=False)
    size = db.Column(db.String(64), nullable=True)
    rows = db.Column(db.Integer, nullable=True)
    cols = db.Column(db.Integer, nullable=True)
    num_wells = db.Column(db.Integer, nullable=True)
    name = db.Column(db.String(255), nullable=True)
    description = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(32), nullable=False, default="ACTIVE")
    properties_json = db.Column(db.JSON, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    project = db.relationship("Project", back_populates="containers")
    wells = db.relationship("Well", back_populates="container", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        """Return a human readable representation of this container."""
        return f"<Container id={self.id} type={self.type} name={self.name}>"

    def to_dict(self) -> dict:
        """Serialize this container to a JSON compatible dictionary.

        :return: dictionary with the container fields; the derived well count
            is included when known. Datetimes are ISO-8601 formatted strings.
        :failure: none.
        """
        return {
            "id": self.id,
            "project_id": self.project_id,
            "type": self.type,
            "size": self.size,
            "rows": self.rows,
            "cols": self.cols,
            "num_wells": self.num_wells,
            "name": self.name,
            "description": self.description,
            "status": self.status,
            "properties": self.properties_json,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
