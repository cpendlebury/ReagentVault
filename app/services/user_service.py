"""User domain service for ReagentVault.

Role: creates user accounts and verifies credentials using salted password
hashes.

Direction of control: the service hashes passwords with Werkzeug and checks
presented credentials against stored hashes.

Known gaps: no password policy enforcement at the API layer and no email
verification exist yet.
"""

from werkzeug.security import check_password_hash, generate_password_hash

from ..db import db
from ..models import User


class UserService:
    """Coordinates user account use cases for authentication."""

    def create_user(self, email: str, password: str) -> User:
        """Create a user account with a salted password hash.

        :param email: account email address; must not be blank, longer than 255
            characters, or already in use.
        :param password: account password; must be at least 8 characters long.
        :return: the persisted User.
        :failure: raises ValueError when the email or password is invalid, or
            when the email is already registered.
        """
        clean_email = (email or "").strip().lower()
        if not clean_email:
            raise ValueError("User email must not be blank.")
        if len(clean_email) > 255:
            raise ValueError("User email must not exceed 255 characters.")
        if len(password) < 8:
            raise ValueError("User password must be at least 8 characters long.")

        if self.get_user_by_email(clean_email) is not None:
            raise ValueError(f"User '{clean_email}' already exists.")

        user = User(email=clean_email, password_hash=generate_password_hash(password))
        db.session.add(user)
        db.session.commit()
        db.session.refresh(user)
        return user

    def get_user_by_email(self, email: str) -> User | None:
        """Fetch a user by its lowercased email address.

        :param email: account email address to look up.
        :return: matching User or None when no user has that email.
        """
        return db.session.query(User).filter(db.func.lower(User.email) == (email or "").strip().lower()).first()

    def get_user(self, user_id: int | None) -> User | None:
        """Fetch a user by its identifier.

        :param user_id: user database identifier; may be None.
        :return: matching User or None when absent.
        """
        if user_id is None:
            return None
        return db.session.get(User, user_id)

    def authenticate(self, email: str, password: str) -> User | None:
        """Verify a presented email and password against a stored hash.

        :param email: account email address presented at login.
        :param password: plaintext password presented at login.
        :return: matching User when credentials are valid, otherwise None.
        """
        user = self.get_user_by_email(email)
        if user is None:
            return None
        if not check_password_hash(user.password_hash, password or ""):
            return None
        return user
