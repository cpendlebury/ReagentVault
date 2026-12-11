"""Lab member database model for ReagentVault.

Role: persistence for the access a user has to one laboratory: READ, WRITE, or
ADMIN. Access applies to every project of the lab.

Direction of control: the class maps onto the ``lab_member`` table; services
and API layers read and write instances through it.

Known gaps: the access level is global to the lab; there is no per-project
override or per-record sharing.
"""

from datetime import datetime, timezone

from ..db import db


class LabMember(db.Model):
    """The access level of one user in one lab."""

    __tablename__ = "lab_member"
    __table_args__ = (
        db.UniqueConstraint("lab_id", "user_id", name="uq_lab_member"),
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    lab_id = db.Column(db.Integer, db.ForeignKey("lab.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    # READ can view, WRITE can also change records, ADMIN can also manage the
    # lab, its projects, and its members. The access service validates it.
    access_level = db.Column(db.String(16), nullable=False, default="READ")
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    lab = db.relationship("Lab", back_populates="members")
    user = db.relationship("User", back_populates="memberships")

    def __repr__(self) -> str:
        """Return a human readable representation of this membership."""
        return f"<LabMember lab_id={self.lab_id} user_id={self.user_id} level={self.access_level}>"

    def to_dict(self) -> dict:
        """Serialize this membership to a JSON compatible dictionary.

        :return: dictionary with the lab, user, and access level.
        :failure: none.
        """
        return {
            "id": self.id,
            "lab_id": self.lab_id,
            "user_id": self.user_id,
            "access_level": self.access_level,
        }
