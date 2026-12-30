"""The names of this installation's two cookies, the session's and the CSRF token's.

A browser keeps cookies per host, not per port, so two of these apps on one host (this computer's at ``localhost:8790``
and a station's through its tunnel at ``localhost:18790``) share theirs: under one name, signing in to one replaced the
other's login. So both names end in this installation's own suffix.

The suffix comes from what every installation has and keeps: the computer's id (``/etc/machine-id``, else the host's
name) and the folder it lives in (an instance's home, else the checkout). Not from the secret key: an installation
from before backlog 1105 may still have the example's, as others do, and ``./stack new-secret-key`` changes it. Hashed, so
a name tells neither.
"""

import hashlib
import socket
from pathlib import Path

MACHINE_ID = Path("/etc/machine-id")
# Every installation's names until each got its own: a sign-in removes them from the browser (core/auth_views.py).
OLD_NAMES = ("jsw_sessionid", "jsw_csrftoken")


def computer() -> str:
    try:
        said = MACHINE_ID.read_text().strip()
    except OSError:
        said = ""
    return said or socket.gethostname()


def names(home) -> tuple[str, str]:
    """``(session cookie, CSRF cookie)`` of the installation that lives in ``home`` on this computer."""
    suffix = hashlib.sha256(f"jsw-cookies:{computer()}:{home}".encode()).hexdigest()[:10]
    return tuple(f"{name}_{suffix}" for name in OLD_NAMES)
