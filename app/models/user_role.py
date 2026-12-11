"""User role database model for ReagentVault.

Role: persistence for the optional role assignment of a user account. A user
without a row has the default USER role; the ADMIN role unlocks user
administration.

Direction of control: the class maps onto the ``user_role`` table; services
and API layers read and write instances through it.

Known gaps: only ADMIN and USER are used. The legacy reader, writer, creator,
and admin levels per project and lab, and any lab scoping, are not modelled.
"""

from datetime import datetime, timezone

from ..db import db


class UserRole(db.Model):
    """One role assignment for a user account."""

    __tablename__ = "user_role"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    # One role per user. The unique constraint also serves the lookup by user.
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, unique=True)
    role = db.Column(db.String(32), nullable=False, default="USER")
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    user = db.relationship("User", back_populates="role")

    def __repr__(self) -> str:
        """Return a human readable representation of this role assignment."""
        return f"<UserRole user_id={self.user_id} role={self.role}>"

    def to_dict(self) -> dict:
        """Serialize this role assignment to a JSON compatible dictionary.

        :return: dictionary with the user identifier and role.
        :failure: none.
        """
        return {"user_id": self.user_id, "role": self.role}
