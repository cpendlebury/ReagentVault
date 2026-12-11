"""Login rate limiter for ReagentVault.

Role: counts failed login attempts per key in a fixed time window and reports
when a key must be refused. It slows password guessing without a database or an
external store.

Direction of control: the API and web login routes ask it before checking
credentials, record a failure when the check fails, and reset the key on
success. The clock is injectable so tests do not sleep.

Known gaps: the state lives in the process, so each worker has its own counters
and a restart clears them. A multi-process deployment needs a shared store.
A distributed attacker with many addresses is slowed, not stopped.
"""

import math
import threading
import time


class LoginRateLimiter:
    """A fixed-window counter of failed attempts per key."""

    def __init__(self, max_attempts: int = 5, window_seconds: float = 900, clock=time.monotonic):
        """Create a limiter.

        :param max_attempts: failures allowed per key inside the window.
        :param window_seconds: length of the window in seconds.
        :param clock: function returning the current time in seconds; tests
            pass a fake clock.
        """
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._clock = clock
        self._attempts: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> list[float]:
        """Drop the attempts of a key that left the window.

        :param key: limiter key.
        :param now: current time in seconds.
        :return: the remaining attempt timestamps.
        """
        cutoff = now - self.window_seconds
        stamps = [stamp for stamp in self._attempts.get(key, []) if stamp > cutoff]
        if stamps:
            self._attempts[key] = stamps
        else:
            self._attempts.pop(key, None)
        return stamps

    def is_blocked(self, key: str) -> bool:
        """Return True when the key reached the attempt limit.

        :param key: limiter key.
        :return: True when the key is blocked in the current window.
        """
        with self._lock:
            return len(self._prune(key, self._clock())) >= self.max_attempts

    def record_failure(self, key: str) -> None:
        """Record one failed attempt for the key.

        :param key: limiter key.
        :return: None.
        """
        with self._lock:
            now = self._clock()
            stamps = self._prune(key, now)
            stamps.append(now)
            self._attempts[key] = stamps

    def reset(self, key: str) -> None:
        """Forget the attempts of the key, called after a successful login.

        :param key: limiter key.
        :return: None.
        """
        with self._lock:
            self._attempts.pop(key, None)

    def retry_after(self, key: str) -> int:
        """Return the seconds until the key leaves the blocked state.

        :param key: limiter key.
        :return: zero when the key is allowed, otherwise a positive number of
            seconds, rounded up.
        """
        with self._lock:
            now = self._clock()
            stamps = self._prune(key, now)
            if len(stamps) < self.max_attempts:
                return 0
            # The block ends when the oldest attempt that keeps the count at
            # the limit leaves the window. Round the remainder up to a whole
            # second, with at least one second when blocked.
            oldest = stamps[len(stamps) - self.max_attempts]
            return max(1, math.ceil(self.window_seconds - (now - oldest)))
