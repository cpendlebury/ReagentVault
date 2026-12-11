"""Project member database model for ReagentVault.

Role: persistence for the access a user has to one project: READ, WRITE, or
ADMIN.

Direction of control: the class maps onto the ``project_member`` table;
services and API layers read and write instances through it.

Known gaps: the access levels are global to the project; there is no per-record
sharing, and no lab-level membership.
"""

from datetime import datetime, timezone

from ..db import db


class ProjectMember(db.Model):
    """The access level of one user in one project."""

    __tablename__ = "project_member"
    __table_args__ = (
        db.UniqueConstraint("project_id", "user_id", name="uq_project_member"),
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    project_id = db.Column(db.Integer, db.ForeignKey("project.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    # READ can view, WRITE can also change records, ADMIN can also manage the
    # project and its members. The access service validates the value.
    access_level = db.Column(db.String(16), nullable=False, default="READ")
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    project = db.relationship("Project", back_populates="members")
    user = db.relationship("User", back_populates="memberships")

    def __repr__(self) -> str:
        """Return a human readable representation of this membership."""
        return f"<ProjectMember project_id={self.project_id} user_id={self.user_id} level={self.access_level}>"

    def to_dict(self) -> dict:
        """Serialize this membership to a JSON compatible dictionary.

        :return: dictionary with the project, user, and access level.
        :failure: none.
        """
        return {
            "id": self.id,
            "project_id": self.project_id,
            "user_id": self.user_id,
            "access_level": self.access_level,
        }
