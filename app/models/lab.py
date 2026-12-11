"""Lab database model for ReagentVault.

Role: persistence for a laboratory, the top level of the scoping hierarchy. A
lab owns projects, and reagents and storage records are scoped to a project.

Direction of control: the class maps onto the ``lab`` table; services and API
layers read and write instances through it.

Known gaps: membership is per project only; there is no lab-level role, and no
institution or address fields.
"""

from datetime import datetime, timezone

from ..db import db


class Lab(db.Model):
    """A laboratory that groups projects."""

    __tablename__ = "lab"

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

    projects = db.relationship("Project", back_populates="lab", cascade="all, delete-orphan")
    members = db.relationship("LabMember", back_populates="lab", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        """Return a human readable representation of this lab."""
        return f"<Lab id={self.id} name={self.name}>"

    def to_dict(self) -> dict:
        """Serialize this lab to a JSON compatible dictionary.

        :return: dictionary with the lab fields; datetimes are ISO-8601
            formatted strings.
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
