"""User database model for ReagentVault.

Role: persistence for the user accounts that authenticate against the JSON
API.

Direction of control: the class maps onto the ``user`` table; services and API
layers read and write instances through it.

Known gaps: no password policy, no email verification, and no lab scoping are
applied yet. The optional role assignment lives in the ``UserRole`` model.
"""

from datetime import datetime, timezone

from ..db import db


class User(db.Model):
    """A laboratory user account that can authenticate to the JSON API."""

    __tablename__ = "user"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    email = db.Column(db.String(255), nullable=False, unique=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    role = db.relationship("UserRole", back_populates="user", uselist=False, cascade="all, delete-orphan")
    memberships = db.relationship("ProjectMember", back_populates="user", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        """Return a human readable representation of this user."""
        return f"<User id={self.id} email={self.email}>"

    def to_dict(self) -> dict:
        """Serialize this user to a JSON compatible dictionary.

        :return: dictionary with the user fields; the password hash is never
            included. Datetimes are ISO-8601 formatted strings.
        :failure: none.
        """
        return {
            "id": self.id,
            "email": self.email,
            "role": self.role.role if self.role else "USER",
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
