"""The app's own ``git fetch`` calls, tried again when all they lost is a ref's lock.

Two fetches of one checkout whose remote moved (a sync, a playground being made, a landing) read the same old ref, and
the second to write it fails: ``cannot lock ref …: is at X but expected Y``, though X is what it wanted. Another try
reads the ref as it is now. The plugin's scripts do the same in one place of their own (``fetch_again`` in repos.sh).
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import TypeVar

TRIES = 4
WAIT_S = 1.0
_LOST = re.compile(r"cannot lock ref .*: (is at [0-9a-f]+ but expected [0-9a-f]+$|reference already exists$"
                   r"|Unable to create .*\.lock.: File exists)")
_ERROR = re.compile(r"^(error|fatal):")

T = TypeVar("T")


def lost_lock(said: str) -> bool:
    """Whether git's words name a ref's lost lock and no other error: a name in the way, a lock that can't be made
    (Permission denied) or an origin that can't be reached is a failure of its own."""
    lines = [line.rstrip() for line in (said or "").splitlines()]
    lost = [line for line in lines if _LOST.search(line)]
    return bool(lost) and not any(_ERROR.match(line) for line in lines if line not in lost)


def fetch_again(fetch: Callable[[], T], said: Callable[[T], str]) -> T:
    """``fetch()``'s result, called again (``TRIES`` in all) while ``said(result)``, what git printed, is only a lost
    lock. Any other failure, and a lock still lost at the last try, is returned as it is."""
    for _ in range(TRIES - 1):
        done = fetch()
        if not lost_lock(said(done)):
            return done
        time.sleep(WAIT_S)
    return fetch()
