"""User domain service for ReagentVault.

Role: creates and maintains user accounts, verifies credentials using salted
password hashes, and assigns the optional ADMIN role that unlocks user
administration.

Direction of control: the service hashes passwords with Werkzeug, checks
presented credentials against stored hashes, and reads and writes role rows.

Known gaps: only a minimum password length is enforced, there is no email
verification, and the role is a single global value rather than the legacy
per-project access level.
"""

from werkzeug.security import check_password_hash, generate_password_hash

from ..db import db
from ..models import User, UserRole

# Roles understood by the service. USER is the default and needs no row.
ROLES = ("ADMIN", "USER")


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

    # ------------------------------------------------------------------
    # Role operations
    # ------------------------------------------------------------------

    def get_role(self, user_id: int | None) -> str | None:
        """Return the role of a user.

        :param user_id: user identifier, may be None.
        :return: ADMIN or USER, or None when the user is absent. A user
            without a role row is USER.
        """
        user = self.get_user(user_id)
        if user is None:
            return None
        return user.role.role if user.role is not None else "USER"

    def is_admin(self, user_id: int | None) -> bool:
        """Return True when the user holds the ADMIN role.

        :param user_id: user identifier, may be None.
        :return: True for an existing administrator, False otherwise.
        """
        return self.get_role(user_id) == "ADMIN"

    def set_user_role(self, user_id: int, role: str) -> User:
        """Assign a role to a user.

        :param user_id: identifier of the user to change.
        :param role: ADMIN or USER, case insensitive.
        :return: the refreshed User.
        :failure: raises ValueError when the role is unknown or the user does
            not exist. Assigning USER removes the role row.
        """
        cleaned = str(role or "").strip().upper()
        if cleaned not in ROLES:
            raise ValueError("Role must be ADMIN or USER.")
        user = self.get_user(user_id)
        if user is None:
            raise ValueError(f"User {user_id} does not exist.")

        if cleaned == "USER":
            # The delete-orphan cascade removes the role row when it is unset.
            user.role = None
        elif user.role is None:
            user.role = UserRole(role=cleaned)
        else:
            user.role.role = cleaned

        db.session.commit()
        db.session.refresh(user)
        return user

    # ------------------------------------------------------------------
    # Administration operations
    # ------------------------------------------------------------------

    def list_users(self, limit: int | None = None, offset: int | None = None) -> list:
        """List user accounts ordered by identifier.

        :param limit: optional maximum number of rows.
        :param offset: optional number of rows to skip.
        :return: list of User objects; empty when none are stored.
        """
        statement = db.session.query(User).order_by(User.id)
        if offset is not None:
            statement = statement.offset(offset)
        if limit is not None:
            statement = statement.limit(limit)
        return statement.all()

    def count_users(self) -> int:
        """Count user accounts.

        :return: number of stored users.
        """
        return db.session.query(User).count()

    def update_user_email(self, user_id: int, email: str):
        """Change the email address of a user.

        :param user_id: identifier of the user to update.
        :param email: new email address, unique and at most 255 characters.
        :return: the refreshed User, or None when the user is absent.
        :failure: raises ValueError when the email is blank, too long, or
            already used by another account.
        """
        user = self.get_user(user_id)
        if user is None:
            return None

        clean_email = (email or "").strip().lower()
        if not clean_email:
            raise ValueError("User email must not be blank.")
        if len(clean_email) > 255:
            raise ValueError("User email must not exceed 255 characters.")
        existing = self.get_user_by_email(clean_email)
        if existing is not None and existing.id != user.id:
            raise ValueError(f"User '{clean_email}' already exists.")

        user.email = clean_email
        db.session.commit()
        db.session.refresh(user)
        return user

    def set_password(self, user_id: int, password: str):
        """Replace the password of a user.

        :param user_id: identifier of the user to update.
        :param password: new plaintext password, at least 8 characters.
        :return: the refreshed User, or None when the user is absent.
        :failure: raises ValueError when the password is too short.
        """
        user = self.get_user(user_id)
        if user is None:
            return None
        if len(password or "") < 8:
            raise ValueError("User password must be at least 8 characters long.")

        user.password_hash = generate_password_hash(password)
        db.session.commit()
        db.session.refresh(user)
        return user

    def delete_user(self, user_id: int) -> bool:
        """Delete a user account and its role assignment.

        :param user_id: identifier of the user to delete.
        :return: True when deleted, False when the user was absent.
        """
        user = self.get_user(user_id)
        if user is None:
            return False

        db.session.delete(user)
        db.session.commit()
        return True
