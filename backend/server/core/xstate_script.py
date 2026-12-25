"""**The XState script** (``backend/xstate/step.ts``), as the app calls it: a machine described, started, taken one step.
A calculation in a Node process of its own: files, state and event in, the new state and what to start out, all JSON. It
starts nothing, remembers nothing and reads no database, so it can be asked again at any time, and asking changes nothing.

The process has no environment and may read only the script's own folder (Node's ``--permission``): a machine's files come
in the request. ``core.machine_jobs`` is the only caller, never inside a transaction.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

from django.conf import settings

from . import json_shape, worker_proc

FILES = (".ts", ".js", ".json")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,99}$")


class MachineError(Exception):
    """The machine can't be loaded, or can't take this step: why, in words for whoever wrote it."""


def read_files(name: str) -> dict[str, str]:
    """``machines/<name>/`` as it is now: ``{path: text}``."""
    folder = Path(settings.JSW_MACHINES_ROOT) / name
    if not NAME_RE.match(name or "") or not (folder / "main.ts").is_file():
        raise MachineError(f"there is no machine {name!r} in {settings.JSW_MACHINES_ROOT}")
    found = {}
    for path in sorted(folder.rglob("*")):
        inside = path.relative_to(folder)
        if path.is_file() and path.suffix in FILES and not any(p.startswith(".") or p == "node_modules" for p in inside.parts):
            found[inside.as_posix()] = path.read_text(encoding="utf-8")
    return found


def sha_of(name: str, files: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps([name, files], sort_keys=True).encode("utf-8")).hexdigest()


def _ask(**request) -> dict:
    script = Path(settings.JSW_XSTATE_DIR)
    # Found here, by the app's own PATH: the process gets no environment, so a bare name (CI's) would be looked for in
    # /bin and /usr/bin only.
    node = shutil.which(settings.JSW_NODE)
    if node is None:
        where = "" if "/" in settings.JSW_NODE else " on the app's PATH"
        raise MachineError(f"the XState script can't be started ({settings.JSW_NODE}): there is no such program{where} "
                           "(JSW_NODE says which Node to use)")
    command = [node, "--permission", f"--allow-fs-read={script}/", str(script / "step.ts")]
    try:
        # Its input from a file, not a pipe: worker_proc.communicate (which beats for a Dagster op) writes none.
        done = _run(command, json.dumps(request))
    except subprocess.TimeoutExpired:
        raise MachineError(f"the machine took longer than {settings.JSW_STEP_TIMEOUT_S:g} s over one step") from None
    except OSError as exc:
        raise MachineError(f"the XState script can't be started ({node}): {exc}") from None
    try:
        answer = json.loads(done.stdout)
    except ValueError:
        said = (done.stderr or b"").decode("utf-8", "replace").strip()[-1500:]
        raise MachineError(f"the XState script broke (exit {done.returncode}): {said or 'it said nothing'}") from None
    if not answer.pop("ok"):
        raise MachineError(answer["error"])
    if why := json_shape.problems(answer, {}, "the script's answer"):
        raise MachineError(why)
    return json_shape.storable(answer)


def _run(command: list[str], text: str) -> subprocess.CompletedProcess:
    import tempfile

    with tempfile.TemporaryFile() as stdin:
        stdin.write(text.encode("utf-8"))
        stdin.seek(0)
        return worker_proc.communicate(command, timeout_s=settings.JSW_STEP_TIMEOUT_S, stdin=stdin, env={})


def describe(files: dict[str, str]) -> dict:
    """What the machine is: ``{id, input, answers, cards, prompts, blocks, events}``. Refused, with the reason, when it uses
    something this app doesn't run, or a schema this app doesn't check."""
    about = _ask(do="describe", files=files)
    if about["input"] is None:
        raise MachineError("the machine says nothing of its input (its root's meta.input, a schema)")
    for name in ("answers", "cards"):
        if not isinstance(about[name], dict):
            raise MachineError(f"answers.ts's {name} must be an object, a schema by name")
    prompts = about["prompts"]
    if not isinstance(prompts, dict) or not all(isinstance(text, str) and text.strip() for text in prompts.values()):
        raise MachineError("prompts.ts's prompts must be an object, a text by role")
    schemas = {"its input": about["input"], **{f"the {k}'s answer": v for k, v in about["answers"].items()},
               **{f"the data of {k}'s card": v for k, v in about["cards"].items()}}
    for what, schema in schemas.items():
        if why := json_shape.unknown(schema, what):
            raise MachineError(why)
    return about


def start(files: dict[str, str], given: dict) -> dict:
    """The machine's first step: ``{state, at, ended, output, start: [{id, block, at, input}], left, taken, why}``."""
    return _ask(do="start", files=files, input=given)


def step(files: dict[str, str], state: dict, event: dict) -> dict:
    """``state`` after ``event``, in ``start``'s shape: ``taken`` false when nothing in the machine takes it now."""
    return _ask(do="step", files=files, state=state, event=event)
