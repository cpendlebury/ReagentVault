"""Login throttling glue for ReagentVault.

Role: derives the rate limit keys from the request and applies the application's
limiters, so the JSON API and the web form share one policy. Two keys are
counted: the client address with the account, and the client address alone.

Direction of control: the two login routes call these functions before and
after their credential check.

Known gaps: ``request.remote_addr`` is the proxy address unless the deployment
configures ProxyFix correctly. The counters are per process, as documented on
the limiter.
"""

from flask import current_app, request


def _limiters():
    """Return the (account, address) limiters of the application.

    :return: tuple of the two LoginRateLimiter instances.
    """
    return (
        current_app.extensions["login_pair_limiter"],
        current_app.extensions["login_ip_limiter"],
    )


def _keys(email: str) -> tuple[str, str]:
    """Build the account and address keys of the request.

    :param email: email presented at login, in any case.
    :return: the (address|account, address) keys.
    """
    address = request.remote_addr or "unknown"
    return f"{address}|{(email or '').strip().lower()}", f"ip:{address}"


def login_retry_after(email: str) -> int:
    """Return the seconds to wait when the login is blocked.

    :param email: email presented at login.
    :return: zero when allowed, otherwise the longest wait of the two keys.
    """
    pair_limiter, ip_limiter = _limiters()
    pair_key, ip_key = _keys(email)
    return max(pair_limiter.retry_after(pair_key), ip_limiter.retry_after(ip_key))


def record_login_failure(email: str) -> None:
    """Record one failed login against both keys.

    :param email: email presented at login.
    :return: None.
    """
    pair_limiter, ip_limiter = _limiters()
    pair_key, ip_key = _keys(email)
    pair_limiter.record_failure(pair_key)
    ip_limiter.record_failure(ip_key)


def reset_login_failures(email: str) -> None:
    """Clear the account key after a successful login.

    The address counter is kept, so one success does not wipe the evidence of a
    broad attack from the same address.

    :param email: email presented at login.
    :return: None.
    """
    pair_limiter, _ip_limiter = _limiters()
    pair_key, _ip_key = _keys(email)
    pair_limiter.reset(pair_key)
