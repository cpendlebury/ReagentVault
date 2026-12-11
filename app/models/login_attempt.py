"""Login attempt database model for ReagentVault.

Role: persistence for the timestamps of failed logins, so several worker
processes share one rate-limit window and a restart does not clear it.

Direction of control: the database-backed limiter store writes and reads rows;
no route touches the model directly.

Known gaps: rows are pruned when a failure is recorded, so an idle database
keeps the last window of rows until the next attempt.
"""

from ..db import db


class LoginAttempt(db.Model):
    """One failed login timestamp for one limiter key."""

    __tablename__ = "login_attempt"
    __table_args__ = (
        db.Index("ix_login_attempt_key_time", "limiter_key", "attempted_at"),
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    # Key built by app.login_throttle, for example "127.0.0.1|user@example.com".
    limiter_key = db.Column(db.String(255), nullable=False)
    # Unix time in seconds, so every process compares the same clock.
    attempted_at = db.Column(db.Float, nullable=False)

    def __repr__(self) -> str:
        """Return a human readable representation of this attempt."""
        return f"<LoginAttempt key={self.limiter_key} at={self.attempted_at}>"
