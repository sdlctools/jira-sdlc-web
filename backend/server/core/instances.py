"""A project's instances, read from its issue worktrees (docs/onboarding.md §5, §6.2; slice 5a, JSW-6).

The worktrees come from the git sync (``Worktree`` rows); everything about an instance comes from
the plugin and the project's own stack, never decided here:

| fact | from |
| -- | -- |
| the issue key | the worktree's branch (``feature/<KEY>-…``), else its directory name |
| ``n``, ``owner`` | the owner files under ``~/.local/state/<NAME_PREFIX>/`` (``held_by``, stack contract 4, JSW-133): the N whose ``owner`` names the worktree, the one ``./stack`` handed it (the executor's or a start's ``--instance auto``), none before that; never the key's hash, which two keys can share (JSW-31) |
| ``home`` | the contract's home of N, ``~/.local/state/<NAME_PREFIX>/i<N>`` (``resources.conf``'s prefix) |
| stale numbers | the same owner files: one naming a checkout that no longer exists |
| ``state`` | the exit code of ``./stack status --instance N`` in the worktree (0 only when every service answers, 2 refused), then whether the instance home holds more than logs; never run for a worktree that holds no N |

There is no registry and no claim verb: N's home's ``owner`` file is ./stack's one record of it (the stack plugin's
``skills/_shared/contract.md``, *Instance numbers*), read first, so a held N stays on its row whatever ``status`` does
(hangs, refuses, or the worktree's ``./stack`` predates the contract 4: its status still says the state, as every
contract's does). A worktree holding no N is ``absent`` ("no instance yet"), or ``no_stack`` without a contract-3
``./stack`` (its branch predates the stack, or an older one: a start is refused); one holding two is an ``error``
(``./stack`` refuses ``auto``) until a human tears one down.

**What runs, and with what.** ``./stack status`` is the project's own code: it gets an environment
built from an allow-list (``stack_env``), never the Dagster process's (its database credentials,
Django secrets and tokens), in its own session so a timeout kills what it started. The stack
contract's optional ``STACK_INSTANCE_HOME``/``STACK_MAIN_CHECKOUT`` are not set: the stack, the executor and the app
then agree on the home (``~/.local/state/<NAME_PREFIX>/i<N>``).

**When.** ``sync_project_instances`` (then ``resources.sync_project_resources``, slice 5c) runs every 15 minutes after the git sync (``pipeline/sync.py``)
and when a human asks from the Instances tab (``request_refresh``: the ``sync_queue`` sensor (JSW-126)
launches ``sync_instances_project``, which syncs git first). Never on a page request: ``status``
waits for services to answer.

The rows are replaced in one transaction; a new instance or a changed state emits
``instance.state``, a worktree gone emits ``instance.gone``. A gone worktree's row is kept, as ``gone`` (JSW-26), and
the sync never reads a wiped or gone row again; a new worktree at its path gets a row of its own. A row whose wipe is
queued or running is the wipe's to retire: the sync leaves it alone. A wipe that finishes while the sync reads the
worktrees (before its transaction) leaves its row as the wipe made it, and no second row for its path (JSW-27).

A playground's row (JSW-122, ``core.playgrounds``) isn't an issue worktree's: New playground's make writes it, and a
``playground/<name>`` worktree made outside the app (a terminal's ``repos.sh playground`` or ``./stack clone``) gets the same
row from the sync (``adopt_playgrounds``, item 410: item 376), so chat, Convert to issue and Discard work on it; the sync
then reads it again by its own path (``sync_playgrounds``: its state, or ``gone``). Convert to
issue (JSW-123, ``core.convert``) makes it an issue worktree's row, in place; one whose end the app missed is moved here
(``convert.pending``) before the playgrounds are read.

After the rows, a landed issue's instance that still runs is stopped (``core.landed_stops``, backlog item 181): one
merged outside the app, or busy when it landed.

After the rows, the sync checks every live issue worktree for merge conflicts (``core.conflicts.check_project``,
JSW-32), each against its base and the others, reading the story machine (``repos.sh next``) again where one conflicts
with its base or is already paused. An issue merged by hand on GitHub shows merged once the machine reads it so: the
sync's machine read that follows (``machine.read_project``, every tracked issue not merged yet; JSW-93, where
``repos.sh gate`` was read for the approved ones). The check stays here (JSW-68): it reads external state (GitHub, the
members' git) and records what it found, as the instance read does, at the sync's pace; a minute's sweep would call GitHub sixty times as often. What only moves the app's own rows on is the
liveness sweep's, each minute: a resolution's review waiting to start (``resolutions.advance``), and a refresh request
never run (``liveness.refresh_lost``).
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from . import worker_proc
from .events import emit
from .models import Instance, InstanceOp, Project, Run

# Process basics passed through to a stack when set; nothing else is (ControlFreak's
# pipeline/instance_ops.py PASSTHROUGH_ENV, controlfreak@6c535e6).
PASSTHROUGH_ENV = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TZ", "SHELL", "XDG_RUNTIME_DIR", "DOCKER_HOST")
DEFAULT_PATH = "/usr/local/bin:/usr/bin:/bin"
STATUS_TIMEOUT_S = 60
SCRIPT_TIMEOUT_S = 30
STATUS_TEXT_MAX = 4000
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class InstanceSyncError(RuntimeError):
    pass


@dataclass
class Seen:
    """One instance as read, before it becomes a row."""

    worktree_path: str
    branch: str = ""
    issue_key: str = ""
    n: int | None = None
    state: str = "error"
    owner: str = ""
    home: str = ""
    status_exit: int | None = None
    status_text: str = ""
    conflicts: list = field(default_factory=list)


# --- running things -----------------------------------------------------------------------------


def stack_env(base=None) -> dict[str, str]:
    """The environment a stack gets: the allow-list from ``base``, nothing else."""
    base = os.environ if base is None else base
    env = {key: base[key] for key in PASSTHROUGH_ENV if base.get(key)}
    env.setdefault("PATH", DEFAULT_PATH)
    return env


def _run(argv: list[str], cwd: str, timeout: int) -> tuple[int | None, str, str]:
    """``(exit code, stdout, stderr)``; the exit code is None on a timeout (the group is killed).
    Inside an op it heartbeats the op's row while it waits (``worker_proc.beating``, JSW-19)."""
    try:
        done = worker_proc.communicate(argv, timeout_s=timeout, cwd=cwd, env=stack_env(), stdin=subprocess.DEVNULL,
                                       text=True, errors="replace")
    except OSError as exc:
        return 127, "", str(exc)
    except subprocess.TimeoutExpired as exc:
        return None, exc.output or "", exc.stderr or ""
    return done.returncode, done.stdout, done.stderr


# ``./stack status``'s first line (stack contract 4): which instance this checkout's is. What follows N is the stack's.
STATUS_FIRST_RE = re.compile(r"^instance: ([0-9]+|main|none)(?: \(owner: (.*)\))?")


def parse_status_instance(output: str) -> dict:
    """``./stack status``'s first stdout line: ``{"instance": N | "main" | "none" | None, "owner": <path or "">}``
    (``None`` when the first line isn't the contract's).

    The plugin's contract: ``contract: stack-verbs`` in the stack plugin's contract.md, its cases in
    ``skills/_shared/contracts/stack-verbs.txt`` (``core/tests/test_contracts.py``).
    """
    first = next((line.strip() for line in output.splitlines() if line.strip()), "")
    m = STATUS_FIRST_RE.match(first)
    if not m:
        return {"instance": None, "owner": ""}
    value = m.group(1)
    return {"instance": int(value) if value.isdigit() else value, "owner": (m.group(2) or "").strip()}


def state_dir(conf: str) -> Path | None:
    """Where every instance home of the stack is, ``~/.local/state/<NAME_PREFIX>`` (the contract's), None without a
    readable prefix."""
    from .resources import read_conf

    values, problem = read_conf(conf) if conf else ({}, "no resources.conf")
    prefix = values.get("NAME_PREFIX", "")
    if problem or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", prefix):
        return None
    return Path(os.path.expanduser("~")) / ".local" / "state" / prefix


def home_of(conf: str, n: int) -> str:
    """Instance N's home, the contract's ``~/.local/state/<NAME_PREFIX>/i<N>``; "" when the prefix can't be read."""
    base = state_dir(conf)
    return str(base / f"i{n}") if base is not None else ""


def owner_of(conf: str, n: int) -> tuple[str, str]:
    """``(owner, problem)``: the checkout N's ``owner`` file names ("" when N has none: it is free), or why it can't be
    read. The file is ./stack's one record that N is in use (stack contract 4)."""
    home = home_of(conf, n)
    if not home:
        return "", f"can't read NAME_PREFIX from {conf or 'no resources.conf'}"
    try:
        with open(Path(home) / "owner", encoding="utf-8", errors="replace") as f:
            return f.readline().strip(), ""
    except FileNotFoundError:
        return "", ""
    except OSError as exc:
        return "", f"can't read {home}/owner: {exc.strerror}"


def held_by(conf: str, checkout: str) -> list[int]:
    """Every N whose ``owner`` file names ``checkout`` (by its real path), ascending."""
    base = state_dir(conf)
    if base is None or not base.is_dir():
        return []
    want, found = os.path.realpath(checkout), []
    for entry in base.iterdir():
        m = re.fullmatch(r"i([0-9]+)", entry.name)
        if not m:
            continue
        try:
            owner = (entry / "owner").read_text(encoding="utf-8", errors="replace").splitlines()[0].strip()
        except (OSError, IndexError):
            continue
        if os.path.realpath(owner) == want:
            found.append(int(m.group(1)))
    return sorted(found)


def _clean(text: str) -> str:
    text = ANSI_RE.sub("", text).strip()
    return text if len(text) <= STATUS_TEXT_MAX else "…" + text[-STATUS_TEXT_MAX:]


# --- the facts ----------------------------------------------------------------------------------


def issue_key_of(project: Project, branch: str, path: str) -> str:
    """The project's issue key a worktree is for, by the plugin's names (jira-api-reference.md, branch
    naming): its branch is ``feature/<KEY>-<slug>`` or ``hotfix/<KEY>-<slug>``. Only a worktree
    without a branch (a stale claim's owner) is read by its directory, ``worktree-<KEY>``. Another
    tool's worktree of the same project (ControlFreak's ``cf/<KEY>``) is not an issue worktree."""
    if not project.jira_key:
        return ""
    key = rf"({re.escape(project.jira_key)}-\d+)"
    m = re.match(rf"(?:feature|hotfix)/{key}(?:-|$)", branch) if branch else re.fullmatch(rf"worktree-{key}", Path(path).name)
    return m.group(1) if m else ""


def resources_conf(checkout: str, main: str) -> str:
    """The ``resources.conf`` read for ``checkout``: its own, else the main checkout's; in a workspace whose ``./stack``
    hands its instances to a member's, the one member's that has one (stack contract 4: ``resources.conf_path_of``)."""
    from .resources import conf_path_of

    for root in (checkout, main):
        if conf := conf_path_of(root):
            return conf
    return ""


def has_stack(checkout: str) -> bool:
    stack = Path(checkout) / "stack"
    return stack.is_file() and os.access(stack, os.X_OK)


STACK_MARKER = "# stack-contract: 4"  # line 2 of a ./stack under the stack contract (JSW-133, JSW-151; no older one is read)


def contract_stack(checkout: str) -> bool:
    """Whether ``checkout``'s ./stack follows the stack contract 4: it hands out its own instance numbers and has the
    main checkout's verbs (clone, discard, update). An older one is refused: no compatibility."""
    if not has_stack(checkout):
        return False
    try:
        with open(Path(checkout) / "stack", encoding="utf-8", errors="replace") as f:
            return f.readline() != "" and f.readline().rstrip("\n") == STACK_MARKER
    except OSError:
        return False


def home_in_use(home: str) -> bool:
    """Whether an instance home holds more than its logs and its record (``owner``)."""
    try:
        return any(entry.name not in ("logs", "owner") for entry in os.scandir(home))
    except OSError:
        return False


def read_instance(project: Project, path: str, branch: str, key: str) -> Seen:
    """The worktree's instance. N, its owner and its home come from the owner files (``held_by``), whatever the
    worktree's ``./stack`` is; ``./stack status --instance N`` only says its state (every contract has that verb and
    its exit codes). So a held N is never dropped: not when the worktree's ``./stack`` is older than the contract 4
    (its Stop and Teardown still run it, and a wipe tears N down or refuses), nor when status hangs or refuses.
    A worktree that holds no N runs nothing: "no instance yet", or ``no_stack`` without a contract-3 ``./stack``."""
    seen = Seen(worktree_path=path, branch=branch, issue_key=key)
    conf = resources_conf(path, project.repo_path)
    held = held_by(conf, path)
    if not held:
        seen.state = "absent" if contract_stack(path) else "no_stack"  # no instance yet: a start takes one
        return seen
    if len(held) > 1:
        seen.state = "error"  # ./stack refuses --instance auto then: a human tears all but one down
        seen.status_text = (f"this worktree holds {len(held)} instances (N={', '.join(map(str, held))}): tear down all "
                            f"but one from the main checkout (./stack teardown --instance N)")
        return seen
    seen.n = held[0]
    seen.owner, _ = owner_of(conf, seen.n)
    seen.home = home_of(conf, seen.n)
    if not has_stack(path):
        seen.state = "no_stack"
        return seen
    code, out, err = _run([str(Path(path) / "stack"), "status", "--instance", str(seen.n)], path, STATUS_TIMEOUT_S)
    seen.status_exit = code
    seen.status_text = _clean("\n".join(part for part in (out.strip(), err.strip()) if part))
    first = parse_status_instance(out) if code is not None and contract_stack(path) else {"instance": None}
    if code is None:
        seen.state = "error"
        seen.status_text = _clean(f"./stack status timed out after {STATUS_TIMEOUT_S} s\n{seen.status_text}")
    elif isinstance(first["instance"], int) and first["instance"] != seen.n:
        seen.state = "error"  # the stack reads another N than the owner file: shown, never acted on
        seen.status_text = _clean(f"./stack status names N={first['instance']}, the owner file N={seen.n}\n"
                                  f"{seen.status_text}")
    elif code == 0:
        seen.state = "running"
    elif code == 2:
        seen.state = "error"
    else:
        seen.state = "stopped" if seen.home and home_in_use(seen.home) else "absent"
    return seen


def stale_claims(project: Project, known: set[str]) -> list[Seen]:
    """Numbers whose ``owner`` file names a checkout that no longer exists, that no worktree accounts for: an instance
    never torn down (``./stack teardown --instance N`` from the main checkout removes it). Read here, from the owner
    files: ./stack keeps no other record."""
    conf = resources_conf(project.repo_path, project.repo_path)
    base = state_dir(conf)
    if base is None or not base.is_dir():
        return []
    stale = []
    for entry in sorted(base.iterdir(), key=lambda e: e.name):
        m = re.fullmatch(r"i([0-9]+)", entry.name)
        if not m:
            continue
        try:
            owner = (entry / "owner").read_text(encoding="utf-8", errors="replace").splitlines()[0].strip()
        except (OSError, IndexError):
            continue
        if not owner or os.path.exists(owner) or os.path.realpath(owner) in known:
            continue
        stale.append(Seen(worktree_path=owner, issue_key=issue_key_of(project, "", owner), n=int(m.group(1)),
                          state="stale", owner=owner, home=str(entry)))
    return sorted(stale, key=lambda s: s.n)


def add_conflicts(seen: list[Seen]) -> None:
    """A claim whose owner isn't the row's worktree (``held``). Two rows can't share an N: each is its own claim."""
    for s in seen:
        if s.owner and s.state != "stale" and os.path.realpath(s.owner) != os.path.realpath(s.worktree_path):
            s.conflicts.append({"kind": "held", "with": s.owner})


def read_project_instances(project: Project) -> list[Seen]:
    """Every instance of the project's issue worktrees, plus the stale numbers. Runs scripts; writes nothing."""
    if not os.path.isdir(project.repo_path):
        raise InstanceSyncError(f"no checkout at {project.repo_path}")
    main = os.path.realpath(project.repo_path)
    seen, known = [], set()
    for wt in project.worktrees.all():
        path = os.path.realpath(wt.path)
        if path == main or wt.prunable or not os.path.isdir(path):
            continue
        key = issue_key_of(project, wt.branch, wt.path)
        if not key:
            continue
        known.add(path)
        seen.append(read_instance(project, wt.path, wt.branch, key))
    seen.extend(stale_claims(project, known))
    add_conflicts(seen)
    return seen


# --- the rows -----------------------------------------------------------------------------------


FIELDS = ("branch", "issue_key", "n", "state", "owner", "home", "status_exit", "status_text", "conflicts")


def last_urls(row: Instance) -> dict:
    """A running row's URLs when the sync finds none: its latest op's that has some (a start's or a make's last line,
    ``{"instance": N, "urls": …}``, stack contract 4). The sync clears a row's URLs while it doesn't run; an instance
    then started outside the app (a playground chat's turn, a terminal) runs again with no op of the app's to give them
    back. Its ports are N's (``resources.conf``), so the last start's URLs are the ones it answers on. ``{}`` when no op
    of it had any."""
    op = row.ops.exclude(urls={}).order_by("-created", "-pk").first()
    return dict(op.urls) if op is not None else {}


# ``./stack status``'s service lines are the stack's own (the contract fixes only the first line): agentic-state's
# ``api: running, answers on http://…/health``, this app's own ``  api        running 127.0.0.1:23028  pid 2017893``.
# ``services`` reads what any of them says the same way: a line that starts with a name and says running or not.
_SERVICE_RE = re.compile(r"^\s*([A-Za-z][\w.-]*):?\s+(.*)$")
_URL_RE = re.compile(r"https?://[^\s,;)]+")
_PID_RE = re.compile(r"\bpid\s+([0-9]+)")
_PORT_RE = re.compile(r"\b(?:[0-9]{1,3}(?:\.[0-9]{1,3}){3}|localhost|[\w.-]+\.localhost):([0-9]{2,5})\b")
_HEALTH_PATH = re.compile(r"/(?:api/)?health/?$")
_APP_NAMES = ("userapp", "app", "web", "frontend", "ui", "site")


def _state_of(rest: str) -> str | None:
    """What a service line says of it: ``answering`` (it runs and answers), ``running``, ``down`` (not running,
    stopped, exited, failed); None for a line that says none of these (a heading, a URL list)."""
    low = re.sub(r"\S*/\S*", " ", rest.lower())  # a path or a URL says nothing of it, whatever words it holds
    if re.search(r"(?<![\w-])(not running|stopped|exited|down|failed|dead|not answering)(?![\w-])", low):
        return "down"
    if re.search(r"(?<![\w-])(running|healthy|up)(?![\w-])", low):
        return "answering" if re.search(r"(?<![\w-])(answers|answering|healthy)(?![\w-])", low) else "running"
    return None


def services(status_text: str, urls: dict, running: bool) -> list[dict]:
    """The instance's services for its page's Services block (round 2 of idea 45): one per ``./stack status`` service
    line, in its order, then each URL the status names no service for. Each ``{name, state, url, health_url, port,
    pid, primary}``: ``state`` ``answering`` / ``running`` / ``down`` / ``unknown`` (a URL with no line, or none read
    while it runs); ``url`` the page to open (its URL from the last start, a health URL's origin when that is all
    there is) and ``health_url`` the URL its status checks; ``primary`` the instance's app (a service named as one,
    else the first with a page that isn't a health check). Read from text no contract fixes, so a line it can't read is
    left out, never guessed: the raw report stays on the page."""
    rows: list[dict] = []
    for line in (status_text or "").splitlines()[1:]:  # the first is the contract's ``instance: N``
        m = _SERVICE_RE.match(line)
        if not m or line.strip().startswith(("http", "#")):
            continue
        name, rest = m.group(1), m.group(2)
        state = _state_of(rest)
        if state is None or any(r["name"] == name for r in rows):
            continue
        found = _URL_RE.search(rest)
        port = _PORT_RE.search(rest)
        pid = _PID_RE.search(rest)
        rows.append({"name": name, "state": state, "health_url": found.group(0) if found else "",
                     "port": int(port.group(1)) if port else None, "pid": int(pid.group(1)) if pid else None})
    named = {r["name"] for r in rows}
    for label in urls or {}:
        if label not in named:
            port = _PORT_RE.search(urls[label])
            rows.append({"name": label, "state": "unknown", "health_url": "", "port": int(port.group(1)) if port else None,
                         "pid": None})
    pages = []
    for r in rows:
        url = (urls or {}).get(r["name"], "") or r["health_url"]
        if url and _HEALTH_PATH.search(url.split("?")[0]):
            r["health_url"] = r["health_url"] or url
            url = re.sub(r"^(https?://[^/]+).*$", r"\1/", url)  # the service itself, not its health check
        elif url:
            pages.append(r)  # a page of its own: what the instance's app is picked from
        r["url"] = url
        if not running and r["state"] != "down":
            r["state"] = "unknown"
    primary = next((r for r in pages if r["name"].lower() in _APP_NAMES), pages[0] if pages else None)
    for r in rows:
        r["primary"] = r is primary
    return rows


def sync_project_instances(project: Project) -> dict:
    """Read the project's instances and replace its rows: ``{instances, running, changed}``."""
    # The playgrounds first: one removed outside the app is gone before its claim, stale now, makes a row at its path.
    playgrounds = sync_playgrounds(project)
    reading_from = timezone.now()
    seen = read_project_instances(project)
    now = timezone.now()
    events = []
    with transaction.atomic():
        locked = Project.objects.select_for_update(no_key=True).filter(pk=project.pk).first()
        # A refresh staff asked for (request_refresh) that this read answers: said once it is all read (JSW-42).
        answered = locked is not None and refreshing(locked)
        # The live rows only: a wiped or gone one is kept as it was, never read again (JSW-26). Locked, so a wipe
        # finishing now (it locks its row) waits for this transaction, or has retired the row before it is read here.
        # ``of``: their order joins the project, whose lock would be a full one by it.
        rows = {row.worktree_path: row for row in Instance.objects.select_for_update(of=("self",))
                .filter(project=project, kind="issue").exclude(state__in=Instance.RETIRED)}
        # The same worktree by its real path (JSW-123): a converted playground's row keeps the path its make was told,
        # which may name the worktree another way (a symlink) than git's list does: it is that row, never a second one.
        by_real = {os.path.realpath(path): path for path in rows}
        # A row being wiped is the wipe's: it retires it (wiped, by whom), the sync neither reads nor marks it gone.
        wiping = set(InstanceOp.objects.filter(instance__project=project, action="wipe", status__in=("queued", "running"))
                     .values_list("instance_id", flat=True))
        # A row retired while the worktrees were read (JSW-27: a wipe that finished then): what was read of its path
        # was its worktree before the wipe, not a new one, so it makes no row (a new worktree there gets one next time).
        retired_meanwhile = set(Instance.objects.filter(project=project, kind="issue", state__in=Instance.RETIRED,
                                                        retired_at__gte=reading_from)
                                .values_list("worktree_path", flat=True))
        # A path a live playground's or job's row holds is that row's (JSW-122): a playground repos.sh to-issue renamed
        # (a CLI conversion, JSW-121, or a Convert run not ended yet) is on an issue branch now, but its row stays the
        # playground's until a Convert's end moves it (JSW-123, ``core.convert.adopt``, under this same project lock),
        # and a second live row at one path is refused by the database anyway.
        held = {os.path.realpath(path) for path in Instance.objects.filter(project=project).exclude(kind="issue")
                .exclude(state__in=Instance.RETIRED).values_list("worktree_path", flat=True)}
        for s in seen:
            row = rows.pop(s.worktree_path, None)
            if row is None and (same := by_real.get(os.path.realpath(s.worktree_path))) is not None:
                row = rows.pop(same, None)
            if row is not None and row.pk in wiping:
                continue
            if row is None and (s.worktree_path in retired_meanwhile or os.path.realpath(s.worktree_path) in held):
                continue
            before = row.state if row is not None else None
            if row is None:
                row = Instance(project=project, kind="issue", worktree_path=s.worktree_path)
            for name in FIELDS:
                setattr(row, name, getattr(s, name))
            if row.state != "running":
                row.urls = {}  # a start's URLs hold only while it runs
            elif not row.urls and row.pk is not None:
                row.urls = last_urls(row)  # started outside the app: its last start's (round 2 of idea 45)
            row.checked_at = now
            # Only what the sync owns: a conflict check or a merged-outside mark may land meanwhile, and is kept.
            owned = [*FIELDS, "urls", "checked_at"]
            row.save(update_fields=None if row.pk is None else owned)
            if before != row.state:
                events.append(("instance.state", row, {"key": row.issue_key, "n": row.n, "from": before, "to": row.state}))
        # A converted playground's row (JSW-123) whose worktree is still there, read before git saw its rename (its
        # Worktree row still on playground/<name>, so no key): the same worktree, kept until git's next read. Only
        # then: once git reads it on another branch that names no issue, it is gone as any issue row's would be.
        converted = set(Run.objects.filter(project=project, kind="convert", outcome="converted")
                        .values_list("instance_id", flat=True))
        unrenamed = {os.path.realpath(wt.path) for wt in project.worktrees.all() if wt.branch.startswith("playground/")}
        for row in rows.values():
            if row.pk in wiping:
                continue
            if row.pk in converted and os.path.realpath(row.worktree_path) in unrenamed \
                    and os.path.isdir(row.worktree_path):
                continue
            # Kept as gone (JSW-26): its runs, landings and ops stay with it, read-only.
            row.state, row.retired_at, row.urls, row.conflicts = "gone", now, {}, []
            row.save(update_fields=["state", "retired_at", "urls", "conflicts"])
            events.append(("instance.gone", row, {"key": row.issue_key, "n": row.n, "path": row.worktree_path}))
        project.instances_synced_at = now
        project.save(update_fields=["instances_synced_at"])
        for type_, subject, payload in events:
            emit(type_, subject, payload)
    from .conflicts import check_project
    from .landed_stops import stop_landed
    from .resources import sync_project_resources  # its check compares against every project's conf

    merge = check_project(project)
    resources = sync_project_resources(project)
    stopping = stop_landed(project)
    if answered:
        with transaction.atomic():
            emit("instances.refreshed", project, {"instances": len(seen), "changed": len(events)})
    return {"instances": len(seen), "running": sum(s.state == "running" for s in seen), "changed": len(events),
            "playgrounds": playgrounds, "merge": merge, "resource_fails": resources["fails"],
            "landed_stops": stopping}


def sync_playgrounds(project: Project) -> int:
    """A made playground's row read again (JSW-122): its instance (``read_instance``, as an issue worktree's) while its
    worktree is there, ``gone`` once it isn't (removed outside the app). A row with an op live (its make, a Discard) is
    the op's, and one not made yet (its make refused) has no worktree to read: both are left alone. Its scripts run
    before the transaction, as the issue rows' do. The number of rows whose state changed."""
    from .convert import pending
    from .playgrounds import made

    pending(project)  # a Convert that ended converted and whose row never moved moves now (JSW-123)
    adopt_playgrounds(project)
    rows = [row for row in project.instances.filter(kind="playground").exclude(state__in=Instance.RETIRED)
            if made(row) and not row.ops.filter(status__in=("queued", "running")).exists()]
    read = {row.pk: (read_instance(project, row.worktree_path, row.branch, "")
                     if os.path.isdir(row.worktree_path) else None) for row in rows}
    add_conflicts([seen for seen in read.values() if seen is not None])
    events = []
    now = timezone.now()
    with transaction.atomic():
        for row in (Instance.objects.select_for_update().filter(pk__in=list(read), kind="playground")
                    .exclude(state__in=Instance.RETIRED)):  # one a Convert moved meanwhile is the issues' (JSW-123)
            if row.ops.filter(status__in=("queued", "running")).exists():
                continue  # an op asked for meanwhile: its own read after it
            before, seen = row.state, read[row.pk]
            if seen is None:
                row.state, row.retired_at, row.urls, row.conflicts = "gone", now, {}, []
                row.save(update_fields=["state", "retired_at", "urls", "conflicts"])
                events.append(("instance.gone", row, {"key": "", "n": row.n, "path": row.worktree_path}))
                continue
            for name in FIELDS:
                if name not in ("branch", "issue_key"):
                    setattr(row, name, getattr(seen, name))
            if row.state != "running":
                row.urls = {}
            elif not row.urls:
                row.urls = last_urls(row)  # started outside the app (its chat's turn, a terminal): its last start's
            row.checked_at = now
            row.save()
            if row.state != before:
                events.append(("instance.state", row, {"key": "", "n": row.n, "from": before, "to": row.state}))
        for type_, subject, payload in events:
            emit(type_, subject, payload)
    return len(events)


def adopt_playgrounds(project: Project) -> int:
    """A ``playground/<name>`` worktree with no row (item 410, item 376: made from a terminal, by ``repos.sh playground``
    or the project's ``./stack clone``) gets the row New playground makes, at its real path, ``absent`` until the read
    that follows; ``instance.adopted``. Never a second row: not where a live row of any kind holds its path (a
    converted playground's, an issue's), nor for a branch a live playground's row already has (a New playground whose
    make hasn't said where its worktree is yet). The number of rows made."""
    from .playgrounds import name_refusal

    main = os.path.realpath(project.repo_path)
    found = [(wt.path, wt.branch) for wt in project.worktrees.all()
             if wt.branch.startswith("playground/") and not wt.prunable and os.path.realpath(wt.path) != main
             and not name_refusal(wt.branch.removeprefix("playground/")) and os.path.isdir(wt.path)]
    if not found:
        return 0
    made = []
    with transaction.atomic():
        Project.objects.select_for_update().filter(pk=project.pk).first()  # New playground's lock: one row per name
        live = Instance.objects.filter(project=project).exclude(state__in=Instance.RETIRED)
        paths = {os.path.realpath(p) for p in live.values_list("worktree_path", flat=True)}
        branches = set(live.filter(kind="playground").values_list("branch", flat=True))
        for path, branch in found:
            if os.path.realpath(path) in paths or branch in branches:
                continue
            row = Instance.objects.create(project=project, kind="playground", branch=branch, state="absent",
                                          worktree_path=path, checked_at=timezone.now())
            paths.add(os.path.realpath(path))
            branches.add(branch)
            made.append((row, branch, path))
        # The events last in the transaction, after every write (AGENTS.md), as sync_instances emits its own.
        for row, branch, path in made:
            emit("instance.adopted", row, {"branch": branch, "path": path})
    return len(made)


def request_refresh(project: Project, *, by: str) -> bool:
    """Ask for the project's instances to be read again; False when a refresh is already waiting."""
    with transaction.atomic():
        row = Project.objects.select_for_update().get(pk=project.pk)
        if refreshing(row):
            return False
        row.instances_requested_at = timezone.now()
        row.save(update_fields=["instances_requested_at"])
        emit("instances.refresh_requested", row, {"by": by})
    project.instances_requested_at = row.instances_requested_at
    return True


def refreshing(project: Project) -> bool:
    """A refresh was asked for and hasn't been done since. One never run is liveness's to give up
    (``liveness.refresh_lost``, JSW-68): it drops the request, and a new one may be asked."""
    asked = project.instances_requested_at
    return asked is not None and (project.instances_synced_at is None or project.instances_synced_at < asked)
