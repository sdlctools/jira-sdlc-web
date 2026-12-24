# copied from controlfreak@f0ef543: backend/server/core/repo_registration.py (_git), then owned here
"""Git on a repository the app doesn't own, read-only and without running anything of the repo's.

Used on a path a human typed (registration) and on a registered project's main checkout (the
Setup tab). ``core.fsmonitor=false`` keeps git from starting the repo's fsmonitor hook,
``--no-optional-locks`` keeps ``git status`` from rewriting the index, and the caller's ``GIT_*``
variables are dropped so they can't point git somewhere else. The commands used here run no hooks.
"""

import os
import subprocess

TIMEOUT_S = 10


def safe_git(path: str, *args: str, timeout: int = TIMEOUT_S, errors: str = "strict") -> subprocess.CompletedProcess:
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    return subprocess.run(
        ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", path, *args],
        capture_output=True,
        text=True,
        errors=errors,
        timeout=timeout,
        env=env,
        check=False,
        stdin=subprocess.DEVNULL,
    )
