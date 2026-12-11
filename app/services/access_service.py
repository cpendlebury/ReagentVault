"""Access and scoping service for ReagentVault.

Role: manages labs, projects, and project membership, and answers what a user
may do in a project. A user with no membership has no access; a global ADMIN
(user role) has ADMIN access to every project.

Direction of control: web and API layers ask this service for decisions and
call it to change the scope tables. It reads and writes ``Lab``, ``Project``,
and ``LabMember`` rows and never builds HTTP responses.

Known gaps: the access level is per lab and applies to every project in it;
there is no per-project override, no per-record sharing, and no audit of
membership changes.
"""

from datetime import datetime, timezone

from ..db import db
from ..models import Lab, LabMember, Project, User
from .user_service import UserService

# Ordered from least to most access. A higher level includes the lower ones.
ACCESS_LEVELS = ("READ", "WRITE", "ADMIN")


def default_project_id() -> int | None:
    """Return the identifier of the first project, or None.

    The baseline scoping migration creates a default project, so records
    written without an explicit project stay scoped instead of becoming
    invisible. Callers that name a project are unaffected.

    :return: the first project identifier by id order, or None when no project
        exists.
    """
    project = db.session.query(Project).order_by(Project.id).first()
    return project.id if project is not None else None


def _clean_access_level(access_level) -> str:
    """Normalize and validate an access level.

    :param access_level: READ, WRITE, or ADMIN, case insensitive.
    :return: the canonical level.
    :failure: raises ValueError for any other value.
    """
    cleaned = str(access_level or "").strip().upper()
    if cleaned not in ACCESS_LEVELS:
        raise ValueError("Access level must be READ, WRITE, or ADMIN.")
    return cleaned


class AccessService:
    """Coordinates labs, projects, memberships, and access decisions."""

    # ------------------------------------------------------------------
    # Access decisions
    # ------------------------------------------------------------------

    def readable_projects(self, user_id: int | None) -> list:
        """List the projects a user can read.

        Access is granted by lab membership, so this is every project of every
        lab the user belongs to.

        :param user_id: user identifier, may be None.
        :return: all projects for a global ADMIN, the projects of the member
            labs for everybody else, and an empty list without a user.
        """
        if user_id is None:
            return []
        if UserService().is_admin(user_id):
            return db.session.query(Project).order_by(Project.id).all()
        return (
            db.session.query(Project)
            .join(LabMember, LabMember.lab_id == Project.lab_id)
            .filter(LabMember.user_id == user_id)
            .order_by(Project.id)
            .all()
        )

    def readable_labs(self, user_id: int | None) -> list:
        """List the labs a user can read.

        :param user_id: user identifier, may be None.
        :return: all labs for a global ADMIN, the member labs for everybody
            else, and an empty list without a user.
        """
        if user_id is None:
            return []
        if UserService().is_admin(user_id):
            return db.session.query(Lab).order_by(Lab.id).all()
        return (
            db.session.query(Lab)
            .join(LabMember, LabMember.lab_id == Lab.id)
            .filter(LabMember.user_id == user_id)
            .order_by(Lab.id)
            .all()
        )

    def lab_access_level(self, user_id: int | None, lab_id: int | None) -> str | None:
        """Return the access a user has in a lab.

        :param user_id: user identifier, may be None.
        :param lab_id: lab identifier, may be None.
        :return: ADMIN, WRITE, READ, or None when the user has no access. A
            global ADMIN has ADMIN access everywhere.
        """
        if user_id is None or lab_id is None:
            return None
        if UserService().is_admin(user_id):
            return "ADMIN"
        membership = (
            db.session.query(LabMember)
            .filter(LabMember.lab_id == lab_id, LabMember.user_id == user_id)
            .first()
        )
        return membership.access_level if membership is not None else None

    def access_level(self, user_id: int | None, project_id: int | None) -> str | None:
        """Return the access a user has in a project.

        The level comes from the membership of the project's lab.

        :param user_id: user identifier, may be None.
        :param project_id: project identifier, may be None.
        :return: ADMIN, WRITE, READ, or None when the user has no access.
        """
        project = self.get_project(project_id) if project_id is not None else None
        if project is None:
            return None
        return self.lab_access_level(user_id, project.lab_id)

    def can_read(self, user_id: int | None, project_id: int | None) -> bool:
        """Return True when the user may view the project."""
        return self.access_level(user_id, project_id) in ACCESS_LEVELS

    def can_write(self, user_id: int | None, project_id: int | None) -> bool:
        """Return True when the user may change records in the project."""
        return self.access_level(user_id, project_id) in ("WRITE", "ADMIN")

    def can_admin(self, user_id: int | None, project_id: int | None) -> bool:
        """Return True when the user may manage the project and its members."""
        return self.access_level(user_id, project_id) == "ADMIN"

    # ------------------------------------------------------------------
    # Labs
    # ------------------------------------------------------------------

    def list_labs(self, limit: int | None = None, offset: int | None = None) -> list:
        """List labs ordered by identifier.

        :param limit: optional maximum number of rows.
        :param offset: optional number of rows to skip.
        :return: list of Lab objects; empty when none are stored.
        """
        statement = db.session.query(Lab).order_by(Lab.id)
        if offset is not None:
            statement = statement.offset(offset)
        if limit is not None:
            statement = statement.limit(limit)
        return statement.all()

    def count_labs(self) -> int:
        """Count labs.

        :return: number of stored labs.
        """
        return db.session.query(Lab).count()

    def get_lab(self, lab_id: int):
        """Fetch a lab by identifier.

        :param lab_id: lab database identifier.
        :return: matching Lab or None when absent.
        """
        return db.session.get(Lab, lab_id)

    def get_lab_by_name(self, name: str):
        """Fetch a lab by its exact name, case-insensitively.

        :param name: lab name to look up.
        :return: matching Lab or None.
        """
        return db.session.query(Lab).filter(db.func.lower(Lab.name) == (name or "").strip().lower()).first()

    def create_lab(self, name: str, description: str | None = None, status: str = "ACTIVE") -> Lab:
        """Create a lab.

        :param name: unique lab name, at most 128 characters.
        :param description: optional description.
        :param status: lifecycle status, ACTIVE by default.
        :return: the persisted Lab.
        :failure: raises ValueError when the name is blank, too long, or used.
        """
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Lab name must not be blank.")
        if len(clean_name) > 128:
            raise ValueError("Lab name must not exceed 128 characters.")
        if self.get_lab_by_name(clean_name) is not None:
            raise ValueError(f"Lab '{clean_name}' already exists.")

        lab = Lab(name=clean_name, description=description, status=status)
        db.session.add(lab)
        db.session.commit()
        db.session.refresh(lab)
        return lab

    def update_lab(self, lab_id: int, updates: dict):
        """Apply a partial update to a lab.

        :param lab_id: identifier of the lab.
        :param updates: supported keys are name, description and status.
        :return: the updated Lab, or None when absent.
        :failure: raises ValueError when the name is invalid or used by
            another lab.
        """
        lab = self.get_lab(lab_id)
        if lab is None:
            return None

        if "name" in updates:
            clean_name = str(updates["name"] or "").strip()
            if not clean_name:
                raise ValueError("Lab name must not be blank.")
            if len(clean_name) > 128:
                raise ValueError("Lab name must not exceed 128 characters.")
            existing = self.get_lab_by_name(clean_name)
            if existing is not None and existing.id != lab.id:
                raise ValueError(f"Lab '{clean_name}' already exists.")
            lab.name = clean_name
        if "description" in updates:
            lab.description = updates["description"]
        if "status" in updates:
            lab.status = updates["status"]

        lab.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        db.session.refresh(lab)
        return lab

    def delete_lab(self, lab_id: int) -> bool:
        """Delete a lab that has no projects.

        :param lab_id: identifier of the lab.
        :return: True when deleted, False when absent.
        :failure: raises ValueError when projects still reference the lab.
        """
        lab = self.get_lab(lab_id)
        if lab is None:
            return False
        if lab.projects:
            raise ValueError(f"Lab '{lab.name}' still has projects; remove them first.")

        db.session.delete(lab)
        db.session.commit()
        return True

    # ------------------------------------------------------------------
    # Projects
    # ------------------------------------------------------------------

    def list_projects(self, lab_id: int | None = None, limit: int | None = None, offset: int | None = None) -> list:
        """List projects ordered by identifier.

        :param lab_id: optional lab filter.
        :param limit: optional maximum number of rows.
        :param offset: optional number of rows to skip.
        :return: list of Project objects; empty when none match.
        """
        statement = db.session.query(Project)
        if lab_id is not None:
            statement = statement.filter(Project.lab_id == lab_id)
        statement = statement.order_by(Project.id)
        if offset is not None:
            statement = statement.offset(offset)
        if limit is not None:
            statement = statement.limit(limit)
        return statement.all()

    def count_projects(self, lab_id: int | None = None) -> int:
        """Count projects.

        :param lab_id: optional lab filter.
        :return: number of matching projects.
        """
        statement = db.session.query(Project)
        if lab_id is not None:
            statement = statement.filter(Project.lab_id == lab_id)
        return statement.count()

    def get_project(self, project_id: int):
        """Fetch a project by identifier.

        :param project_id: project database identifier.
        :return: matching Project or None when absent.
        """
        return db.session.get(Project, project_id)

    def create_project(self, lab_id: int, name: str, description: str | None = None, status: str = "ACTIVE") -> Project:
        """Create a project inside a lab.

        :param lab_id: owning lab identifier.
        :param name: project name, unique within the lab.
        :param description: optional description.
        :param status: lifecycle status, ACTIVE by default.
        :return: the persisted Project.
        :failure: raises ValueError when the lab is absent or the name is
            blank, too long, or already used in that lab.
        """
        lab = self.get_lab(lab_id)
        if lab is None:
            raise ValueError(f"Lab {lab_id} does not exist.")
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Project name must not be blank.")
        if len(clean_name) > 128:
            raise ValueError("Project name must not exceed 128 characters.")
        duplicate = (
            db.session.query(Project)
            .filter(Project.lab_id == lab_id, db.func.lower(Project.name) == clean_name.lower())
            .first()
        )
        if duplicate is not None:
            raise ValueError(f"Project '{clean_name}' already exists in lab '{lab.name}'.")

        project = Project(lab_id=lab_id, name=clean_name, description=description, status=status)
        db.session.add(project)
        db.session.commit()
        db.session.refresh(project)
        return project

    def update_project(self, project_id: int, updates: dict):
        """Apply a partial update to a project.

        :param project_id: identifier of the project.
        :param updates: supported keys are name, description and status.
        :return: the updated Project, or None when absent.
        :failure: raises ValueError when the name is blank or used by another
            project in the same lab.
        """
        project = self.get_project(project_id)
        if project is None:
            return None

        if "name" in updates:
            clean_name = str(updates["name"] or "").strip()
            if not clean_name:
                raise ValueError("Project name must not be blank.")
            if len(clean_name) > 128:
                raise ValueError("Project name must not exceed 128 characters.")
            duplicate = (
                db.session.query(Project)
                .filter(
                    Project.lab_id == project.lab_id,
                    db.func.lower(Project.name) == clean_name.lower(),
                    Project.id != project.id,
                )
                .first()
            )
            if duplicate is not None:
                raise ValueError(f"Project '{clean_name}' already exists in this lab.")
            project.name = clean_name
        if "description" in updates:
            project.description = updates["description"]
        if "status" in updates:
            project.status = updates["status"]

        project.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        db.session.refresh(project)
        return project

    def delete_project(self, project_id: int) -> bool:
        """Delete a project that has no reagents, containers, or preps.

        :param project_id: identifier of the project.
        :return: True when deleted, False when absent.
        :failure: raises ValueError when records still reference the project.
        """
        project = self.get_project(project_id)
        if project is None:
            return False
        if project.reagents or project.containers or project.preps:
            raise ValueError(f"Project '{project.name}' still has records; move or remove them first.")

        db.session.delete(project)
        db.session.commit()
        return True

    # ------------------------------------------------------------------
    # Membership
    # ------------------------------------------------------------------

    def get_member(self, member_id: int):
        """Fetch a lab membership by identifier.

        :param member_id: membership database identifier.
        :return: matching LabMember or None.
        """
        return db.session.get(LabMember, member_id)

    def list_members(self, lab_id: int) -> list:
        """List the memberships of a lab, ordered by user identifier.

        :param lab_id: lab identifier.
        :return: list of LabMember objects.
        """
        return (
            db.session.query(LabMember)
            .filter(LabMember.lab_id == lab_id)
            .order_by(LabMember.user_id)
            .all()
        )

    def add_member(self, lab_id: int, user_id: int, access_level: str = "READ") -> LabMember:
        """Add a user to a lab, which grants access to all of its projects.

        :param lab_id: lab identifier.
        :param user_id: user identifier.
        :param access_level: READ, WRITE, or ADMIN.
        :return: the persisted LabMember.
        :failure: raises ValueError when the lab or user is absent, the level
            is unknown, or the user is already a member.
        """
        if self.get_lab(lab_id) is None:
            raise ValueError(f"Lab {lab_id} does not exist.")
        if db.session.get(User, user_id) is None:
            raise ValueError(f"User {user_id} does not exist.")
        clean_level = _clean_access_level(access_level)
        existing = (
            db.session.query(LabMember)
            .filter(LabMember.lab_id == lab_id, LabMember.user_id == user_id)
            .first()
        )
        if existing is not None:
            raise ValueError("This user is already a member of the lab.")

        member = LabMember(lab_id=lab_id, user_id=user_id, access_level=clean_level)
        db.session.add(member)
        db.session.commit()
        db.session.refresh(member)
        return member

    def update_member(self, member_id: int, access_level: str):
        """Change the access level of a lab membership.

        :param member_id: membership identifier.
        :param access_level: READ, WRITE, or ADMIN.
        :return: the updated LabMember, or None when absent.
        :failure: raises ValueError for an unknown level.
        """
        member = self.get_member(member_id)
        if member is None:
            return None

        member.access_level = _clean_access_level(access_level)
        member.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        db.session.refresh(member)
        return member

    def remove_member(self, member_id: int) -> bool:
        """Remove a lab membership.

        :param member_id: membership identifier.
        :return: True when removed, False when absent.
        """
        member = self.get_member(member_id)
        if member is None:
            return False

        db.session.delete(member)
        db.session.commit()
        return True
