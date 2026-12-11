"""Login rate limiter for ReagentVault.

Role: counts failed login attempts per key in a fixed time window and reports
when a key must be refused. The attempts live in process memory or in the
shared database, so several workers see one window and a restart does not
clear it.

Direction of control: the API and web login routes ask it before checking
credentials, record a failure when the check fails, and reset the key on
success. The clock and the store are injectable, so tests do not sleep.

Known gaps: the counters are best effort under concurrent writes, because a
load and save are not one atomic operation across processes. A distributed
attacker with many addresses is slowed, not stopped.
"""

import math
import threading
import time

from ..db import db
from ..models import LoginAttempt


class MemoryLoginAttemptStore:
    """Keeps the attempts in this process, for tests and single-process runs."""

    def __init__(self):
        self._entries: dict[str, list[float]] = {}

    def load(self, key: str, cutoff: float) -> list[float]:
        """Return the attempts of a key that are still inside the window.

        :param key: limiter key.
        :param cutoff: timestamps at or before it are expired.
        :return: the remaining timestamps.
        """
        return [stamp for stamp in self._entries.get(key, []) if stamp > cutoff]

    def save(self, key: str, stamps: list[float], cutoff: float) -> None:
        """Replace the attempts of a key.

        :param key: limiter key.
        :param stamps: timestamps to keep.
        :param cutoff: unused in memory; the database store prunes with it.
        :return: None.
        """
        self._entries[key] = list(stamps)

    def clear(self, key: str) -> None:
        """Forget a key.

        :param key: limiter key.
        :return: None.
        """
        self._entries.pop(key, None)


class DatabaseLoginAttemptStore:
    """Keeps the attempts in the shared database, visible to every worker."""

    def load(self, key: str, cutoff: float) -> list[float]:
        """Return the attempts of a key that are still inside the window.

        :param key: limiter key.
        :param cutoff: timestamps at or before it are expired.
        :return: the remaining timestamps, oldest first.
        """
        rows = (
            db.session.query(LoginAttempt)
            .filter(LoginAttempt.limiter_key == key, LoginAttempt.attempted_at > cutoff)
            .order_by(LoginAttempt.attempted_at)
            .all()
        )
        return [row.attempted_at for row in rows]

    def save(self, key: str, stamps: list[float], cutoff: float) -> None:
        """Replace the attempts of a key and prune expired rows.

        The rewrite and the global prune run in one transaction, so the table
        stays small without a background job.

        :param key: limiter key.
        :param stamps: timestamps to keep for the key.
        :param cutoff: timestamps at or before it are expired.
        :return: None.
        """
        db.session.query(LoginAttempt).filter(LoginAttempt.limiter_key == key).delete()
        db.session.query(LoginAttempt).filter(LoginAttempt.attempted_at <= cutoff).delete()
        for stamp in stamps:
            db.session.add(LoginAttempt(limiter_key=key, attempted_at=stamp))
        db.session.commit()

    def clear(self, key: str) -> None:
        """Forget a key.

        :param key: limiter key.
        :return: None.
        """
        db.session.query(LoginAttempt).filter(LoginAttempt.limiter_key == key).delete()
        db.session.commit()


class LoginRateLimiter:
    """A fixed-window counter of failed attempts per key."""

    def __init__(
        self,
        max_attempts: int = 5,
        window_seconds: float = 900,
        clock=time.time,
        store=None,
    ):
        """Create a limiter.

        :param max_attempts: failures allowed per key inside the window.
        :param window_seconds: length of the window in seconds.
        :param clock: function returning Unix time in seconds; tests pass a
            fake clock. Wall time is used because timestamps are shared in the
            database.
        :param store: attempt store; process memory when None.
        """
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._clock = clock
        self._store = store if store is not None else MemoryLoginAttemptStore()
        self._lock = threading.Lock()

    def _stamps(self, key: str, now: float) -> list[float]:
        """Return the attempts of a key inside the window.

        :param key: limiter key.
        :param now: current time in seconds.
        :return: the remaining timestamps.
        """
        return self._store.load(key, now - self.window_seconds)

    def is_blocked(self, key: str) -> bool:
        """Return True when the key reached the attempt limit.

        :param key: limiter key.
        :return: True when the key is blocked in the current window.
        """
        with self._lock:
            return len(self._stamps(key, self._clock())) >= self.max_attempts

    def record_failure(self, key: str) -> None:
        """Record one failed attempt for the key.

        :param key: limiter key.
        :return: None.
        """
        with self._lock:
            now = self._clock()
            stamps = self._stamps(key, now)
            stamps.append(now)
            self._store.save(key, stamps, now - self.window_seconds)

    def reset(self, key: str) -> None:
        """Forget the attempts of the key, called after a successful login.

        :param key: limiter key.
        :return: None.
        """
        with self._lock:
            self._store.clear(key)

    def retry_after(self, key: str) -> int:
        """Return the seconds until the key leaves the blocked state.

        :param key: limiter key.
        :return: zero when the key is allowed, otherwise a positive number of
            seconds, rounded up.
        """
        with self._lock:
            now = self._clock()
            stamps = self._stamps(key, now)
            if len(stamps) < self.max_attempts:
                return 0
            # The block ends when the oldest attempt that keeps the count at
            # the limit leaves the window. Round up to a whole second.
            oldest = stamps[len(stamps) - self.max_attempts]
            return max(1, math.ceil(self.window_seconds - (now - oldest)))
