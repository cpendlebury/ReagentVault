"""Project database model for ReagentVault.

Role: persistence for a project inside a lab. Reagents, containers, and preps
belong to a project, and users reach a project through its membership rows.

Direction of control: the class maps onto the ``project`` table; services and
API layers read and write instances through it.

Known gaps: a project has no owner field; membership with the ADMIN level
governs it. Project-specific settings are not modelled.
"""

from datetime import datetime, timezone

from ..db import db


class Project(db.Model):
    """A project inside one lab, owning reagents and storage records."""

    __tablename__ = "project"
    __table_args__ = (
        db.UniqueConstraint("lab_id", "name", name="uq_project_lab_name"),
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    lab_id = db.Column(db.Integer, db.ForeignKey("lab.id"), nullable=False, index=True)
    name = db.Column(db.String(128), nullable=False)
    description = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(32), nullable=False, default="ACTIVE")
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    lab = db.relationship("Lab", back_populates="projects")
    members = db.relationship("ProjectMember", back_populates="project", cascade="all, delete-orphan")
    reagents = db.relationship("Reagent", back_populates="project")
    containers = db.relationship("Container", back_populates="project")
    preps = db.relationship("Prep", back_populates="project")

    def __repr__(self) -> str:
        """Return a human readable representation of this project."""
        return f"<Project id={self.id} lab_id={self.lab_id} name={self.name}>"

    def to_dict(self) -> dict:
        """Serialize this project to a JSON compatible dictionary.

        :return: dictionary with the project fields; datetimes are ISO-8601
            formatted strings.
        :failure: none.
        """
        return {
            "id": self.id,
            "lab_id": self.lab_id,
            "name": self.name,
            "description": self.description,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
