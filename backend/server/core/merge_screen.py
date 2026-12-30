"""The three-way merge screen: a paused merge conflict resolved by hand, in the app (JSW-34, part C of three;
``docs/architecture.md``).

JSW-32's pause asks a question (JSW-33's card): let the agent resolve it, or **resolve it myself**. This module is the
second answer. The user resolves each conflicted file on a screen that shows git's three stages (base, ours, theirs)
and an editable result. The app commits the merge in the issue's worktree and pushes it, then reads the story machine
(``repos.sh next``) again. Once it stops reading ``conflict``, B's flow takes over: the resolution review runs, then the step that was
waiting resumes (``core.resolutions``). The app never un-pauses on its own reading of the merge.

A screen session is a ``Resolution`` (``by=hand``, ``screen`` set) that stays ``resolving`` until it is saved or
abandoned. Meanwhile no run, landing, wipe or agent resolution starts in the worktree (``resolutions.blocking``,
``setup_runs.queue_run``, ``instance_ops.wipe_refusal``, ``resolutions.start``):

| step | what runs in the worktree | the session |
| -- | -- | -- |
| **open** (``open_screen``) | the merge, the executor's way: ``repos.sh sync`` for members (it commits the clean ones and stops at the first conflict), ``git merge --no-ff --no-commit origin/<base>`` in the root; only in the repos the conflict rows name. Refused with uncommitted changes, or commits on the branch not pushed yet (the save would push them) | ``screen.heads``: each conflicting repo's and every member's HEAD before, to abandon to (Merge again: the pushed heads); ``screen.repos``: each repo's base and conflicted files |
| **a file** (``read_file``, ``write_file``) | ``git ls-files -u`` and ``git cat-file`` read the stages (``:1:`` base, ``:2:`` ours, ``:3:`` theirs); the result is written to the file and staged (``git add``). A binary file, a member pointer, a symlink, a file deleted on one side or one too large is refused: the screen says so and gives the command per choice that resolves it in the worktree (``commands``); so is a write into a repo whose merge is committed (its files read only) | |
| **save** (``save``) | each repo mid-merge is committed once nothing in it is unmerged, then ``repos.sh sync`` again while a member conflicted (the next member may conflict: the screen shows it), then ``repos.sh push`` (members first, the root last), then ``repos.sh next`` | ``screen.pushed``; the machine's lift (``resolutions.lifted``, or ``lift_pushed`` when it lifted mid-merge) moves it to ``reviewing`` |
| **abandon** (``abandon``) | ``git merge --abort`` in each repo mid-merge, and the commits the session made and didn't push are reset (``git reset --keep`` to ``screen.heads``), except in a repo whose HEAD a fetch finds on ``origin/<branch>`` (a push that stopped after the members): kept, and named in the error | ``abandoned`` |

The merge commit is an ordinary merge of ``origin/<base>`` whose parents conflict, which ``repos.sh resolutions``
reads as ``by=hand`` (no ``Conflict-Resolved:`` trailer: that one is the agent's). Its message names the user and the
screen. One action at a time per worktree: a lock file in the worktree's git directory.
"""

from __future__ import annotations

import fcntl
import os
import re
import shlex
import subprocess
import tempfile
from contextlib import contextmanager

from django.db import transaction
from django.utils import timezone

from . import instance_guard, liveness
from .events import emit
from .git_fetch import fetch_again
from .landing import LIVE, _run, _said, conflict_sensitive, machine_conflict, submodule_paths
from .models import Instance, Resolution

GIT_TIMEOUT_S = 60
SYNC_TIMEOUT_S = 300
PUSH_TIMEOUT_S = 300
MAX_BYTES = 512 * 1024
# A conflict marker git writes: the start and the end of a hunk (a line of seven '=' alone can be content).
MARKER_RE = re.compile(r"^(?:<{7}|>{7})(?: |$)", re.M)
KINDS = ("text", "binary", "gitlink", "symlink", "deleted", "too-large")
NOT_TEXT = {
    "binary": "a binary file: resolve it in the worktree",
    "gitlink": "a member pointer (a gitlink): resolve it in the worktree",
    "symlink": "a symbolic link: resolve it in the worktree",
    "deleted": "deleted on one side and changed on the other: resolve it in the worktree (git add or git rm)",
    "too-large": f"larger than {MAX_BYTES // 1024} KB: resolve it in the worktree",
}
COMMIT_MESSAGE = """{key} merge {base}: resolve {n} conflicted file(s) on the merge screen

Resolved by {by} on the web app's three-way merge screen (resolution {res}).
{files}
Resolved-By: jira-sdlc-web merge screen ({by})
"""


class MergeRefused(ValueError):
    """The screen can't do it now (409): the message says why."""


class MergeFailed(Exception):
    """git or the plugin failed in the worktree (502-ish, kept as 409 for the UI): the message is its reason."""


# --- reading git ------------------------------------------------------------------------------------


def _git(cwd: str, *args: str, timeout: int = GIT_TIMEOUT_S) -> tuple[int | None, str, str]:
    return _run(["git", *args], cwd, timeout)


def _git_bytes(cwd: str, *args: str) -> bytes | None:
    """A blob's bytes (``git cat-file``); None when git can't give it."""
    try:
        done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, timeout=GIT_TIMEOUT_S,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def _dir(instance: Instance, repo: str) -> str:
    return instance.worktree_path if repo == "." else os.path.join(instance.worktree_path, repo)


def repo_dirs(instance: Instance, res: Resolution) -> list[str]:
    """The folders of each repo a screen session touched."""
    screen = res.screen or {}
    return [_dir(instance, repo) for repo in sorted(set(screen.get("repos", {})) | set(screen.get("heads", {})))]


def mid_merge(path: str) -> bool:
    code, _, _ = _git(path, "rev-parse", "-q", "--verify", "MERGE_HEAD")
    return code == 0


def unmerged(path: str) -> list[str]:
    code, out, _ = _git(path, "diff", "--name-only", "--diff-filter=U", "-z")
    return sorted(p for p in out.split("\0") if p) if code == 0 else []


def _head(path: str) -> str:
    code, out, _ = _git(path, "rev-parse", "HEAD")
    return out.strip() if code == 0 else ""


def _stages(path: str, file: str) -> dict[int, tuple[str, str]]:
    """``{stage: (mode, sha)}`` of an unmerged file (``git ls-files -u``); empty once it is staged."""
    code, out, _ = _git(path, "ls-files", "-u", "-z", "--", file)
    stages = {}
    for entry in out.split("\0") if code == 0 else []:
        meta, _, name = entry.partition("\t")
        parts = meta.split()
        if name == file and len(parts) == 3:
            stages[int(parts[2])] = (parts[0], parts[1])
    return stages


def _text(data: bytes | None) -> tuple[str | None, str]:
    """``(text, kind)``: ``text`` kind with its text, else the kind that isn't (binary, too-large)."""
    if data is None:
        return None, "text"
    if len(data) > MAX_BYTES:
        return None, "too-large"
    if b"\0" in data[:8000]:
        return None, "binary"
    try:
        return data.decode("utf-8"), "text"
    except UnicodeDecodeError:
        return None, "binary"


def kind_of(path: str, file: str) -> str:
    """What the screen can do with an unmerged file: ``text``, or why it can't show it (``NOT_TEXT``)."""
    stages = _stages(path, file)
    modes = {mode for mode, _ in stages.values()}
    if "160000" in modes:
        return "gitlink"
    if "120000" in modes:
        return "symlink"
    if stages and (2 not in stages or 3 not in stages or not os.path.isfile(os.path.join(path, file))):
        return "deleted"
    for _, sha in stages.values():
        _, kind = _text(_git_bytes(path, "cat-file", "blob", sha))
        if kind != "text":
            return kind
    return "text"


def _cmd(path: str, *steps: list[str]) -> str:
    """``cd <repo> && <step> && …``: each word shell-quoted, so it pastes into a terminal as is."""
    return " && ".join(shlex.join(step) for step in (["cd", path], *steps))


def commands(path: str, file: str, kind: str) -> list[dict]:
    """What the user runs in the worktree for a file the screen can't edit: one ``{"choice", "command"}`` per sensible
    choice (``ours`` / ``theirs`` / ``keep`` / ``delete``; a member pointer's take also names its ``pointer``), each
    command ``cd <repo> && …`` with its path quoted. Empty once git reads the file resolved."""
    stages = _stages(path, file)
    if kind == "text" or not stages:
        return []
    sides = [(name, stages[n]) for name, n in (("ours", 2), ("theirs", 3)) if n in stages]

    def take(side: str) -> tuple[list[str], list[str]]:
        return ["git", "checkout", f"--{side}", "--", file], ["git", "add", "--", file]

    out = []
    if kind == "deleted" and len(sides) == 1:  # the side that changed it: keep the file, or take the other's deletion
        name, _ = sides[0]
        keep = (["git", "add", "--", file],) if os.path.lexists(os.path.join(path, file)) else take(name)
        out.append({"choice": "keep", "side": name, "command": _cmd(path, *keep)})
    else:
        for name, (mode, sha) in sides:
            if kind == "gitlink" and mode == "160000":  # the pointer itself: no checkout of the member moves
                out.append({"choice": name, "pointer": sha,
                            "command": _cmd(path, ["git", "update-index", "--cacheinfo", "160000", sha, file])})
            else:
                out.append({"choice": name, "command": _cmd(path, *take(name))})
    if kind == "deleted" or len(sides) < 2:
        rm = ["git", "rm", "-q", "--cached", "--", file] if kind == "gitlink" else ["git", "rm", "-q", "--", file]
        out.append({"choice": "delete", "command": _cmd(path, rm)})
    return out


# --- the session ------------------------------------------------------------------------------------


def session(instance: Instance) -> Resolution | None:
    """The screen's open session on ``instance``: its latest resolution, while it is a hand one still resolving."""
    from .resolutions import latest

    res = latest(instance)
    return res if res is not None and res.by == "hand" and res.status == "resolving" else None


def open_session_refusal(instance: Instance) -> str:
    """Why another resolution can't start while a screen session is open ("" when none is)."""
    res = Resolution.objects.filter(instance=instance, by="hand", status="resolving").order_by("-pk").first()
    if res is None:
        return ""
    return (f"{res.started_by or 'someone'} is resolving the merge conflict on the merge screen (resolution {res.pk}): "
            "save or abandon it first")


def refusal(instance: Instance) -> str:
    """Why the screen can't act on ``instance``'s worktree now ("" when it can)."""
    from .resolutions import latest
    from .setup_runs import HOLDS_WORKTREE

    if instance.retired:
        return instance.retired_refusal
    if not instance.branch or instance.state == "stale" or not os.path.isdir(instance.worktree_path):
        return "its worktree is gone"
    project = instance.project
    busy = project.runs.filter(liveness.BUSY, kind__in=HOLDS_WORKTREE, checkout_path=instance.worktree_path).first()
    if busy is not None:
        return f"a {busy.get_kind_display()} run is {liveness.standing(busy)} in this worktree (run {busy.pk})"
    if project.landings.filter(worktree_path=instance.worktree_path, status__in=LIVE).exists():
        return "a landing of this issue holds the worktree"
    if instance.ops.filter(action="wipe", status__in=LIVE).exists():
        return "a wipe of this worktree is under way"
    if session(instance) is not None:
        return ""
    current = latest(instance)
    if current is not None and current.status in Resolution.LIVE:
        if current.status == "resolving":
            return f"the agent is resolving the merge conflict (resolution {current.pk}, run {current.resolver_run_id})"
        return f"the merge conflict's resolution waits for its review (resolution {current.pk})"
    if not machine_conflict(instance):  # the machine's state decides (JSW-92)
        return "the issue isn't paused by a merge conflict (Refresh reads it again)"
    return ""


def _check(instance: Instance) -> None:
    instance_guard.refuse("resolve a merge on the merge screen", key=instance.issue_key)  # JSW-126
    if reason := refusal(instance):
        raise MergeRefused(reason)


@contextmanager
def _locked(instance: Instance):
    """One screen action at a time per worktree: a lock file in its git directory (a request holds it for a push)."""
    code, out, err = _git(instance.worktree_path, "rev-parse", "--absolute-git-dir")
    if code != 0 or not out.strip():
        raise MergeFailed(f"can't find the worktree's git directory: {_said(code, out, err)}")
    with open(os.path.join(out.strip(), "jsw-merge-screen.lock"), "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise MergeRefused("another action of the merge screen is under way in this worktree") from None
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _targets(instance: Instance) -> list[tuple[str, str]]:
    """``[(repo, base)]``: the repos whose branch conflicts with its base, as last checked (members before the root)."""
    seen = {}
    for row in instance.merge_conflicts or []:
        if row.get("base") and row.get("result") == "conflict":
            seen[row["repo"]] = row["against"].removeprefix("origin/")
    return sorted(seen.items(), key=lambda item: (item[0] == ".", item[0]))


def _save_screen(res: Resolution, screen: dict, error: str | None = None) -> None:
    res.screen = screen
    fields = ["screen"]
    if error is not None:
        res.error = error[:2000]
        fields.append("error")
    res.save(update_fields=fields)


def _record(instance: Instance, screen: dict, repo: str, base: str) -> None:
    """Keep what is conflicted in ``repo`` now, with each file's kind; a file seen before stays listed (it may be
    resolved already)."""
    path = _dir(instance, repo)
    entry = screen["repos"].setdefault(repo, {"base": base, "files": {}, "merged": True, "committed": ""})
    entry["merged"], entry["base"] = True, base
    for file in unmerged(path):
        entry["files"][file] = kind_of(path, file)


def parse_values(out: str) -> dict[str, str]:
    """``repos.sh sync``'s and ``push``'s ``key=value`` lines (``synced=``, ``conflict=``, ``files=``, ``pushed=``,
    ``error=``). The plugin's contract: ``contract: repos-sync`` in ``repos.sh``, its cases in
    ``skills/_shared/contracts/repos-sync.txt`` (``core/tests/test_contracts.py`` reads them)."""
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


def _sync(instance: Instance, screen: dict) -> None:
    """``repos.sh sync``: each member merges its base; the clean ones are committed, the first conflict stays."""
    from django.conf import settings

    code, out, err = _run(["bash", str(settings.JSW_REPOS_SH), "sync", "--branch", instance.branch],
                          instance.worktree_path, SYNC_TIMEOUT_S)
    values = parse_values(out)
    for repo in (values.get("synced") or "").split():
        screen["repos"].setdefault(repo, {"base": "", "files": {}, "merged": True, "committed": ""})["synced"] = True
    if code == 0:
        screen["synced"] = True
        return
    if code == 1 and values.get("conflict"):
        repo = values["conflict"]
        base = screen["repos"].get(repo, {}).get("base") or dict(_targets(instance)).get(repo, "")
        _record(instance, screen, repo, base)
        screen["synced"] = False
        return
    raise MergeFailed(f"repos.sh sync failed: {values.get('error') or _said(code, out, err)}")


def _merge_root(instance: Instance, screen: dict, base: str) -> None:
    path = instance.worktree_path
    code, out, err = fetch_again(lambda: _git(path, "fetch", "-q", "origin", base, timeout=SYNC_TIMEOUT_S), lambda r: r[2])
    if code != 0:
        raise MergeFailed(f"the root can't fetch origin/{base}: {_said(code, out, err)}")
    code, out, err = _git(path, "merge", "--no-ff", "--no-commit", f"origin/{base}", timeout=SYNC_TIMEOUT_S)
    if code != 0 and not mid_merge(path):  # a conflict leaves a merge in progress; anything else didn't start one
        raise MergeFailed(f"the root's merge of origin/{base} didn't start: {_said(code, out, err)}")
    _record(instance, screen, ".", base)


def _start_merges(instance: Instance, res: Resolution, screen: dict) -> None:
    targets = _targets(instance)
    if not targets:
        raise MergeRefused("no repo conflicts with its base as last checked: Refresh reads it again")
    members = [repo for repo, _ in targets if repo != "."]
    for repo, base in targets:
        screen["repos"].setdefault(repo, {"base": base, "files": {}, "merged": False, "committed": ""})
    try:
        if members and not any(mid_merge(_dir(instance, r)) for r in screen["repos"] if r != "."):
            _sync(instance, screen)
        for repo, base in targets:
            if repo == "." and not mid_merge(instance.worktree_path) and not screen["repos"]["."].get("committed"):
                _merge_root(instance, screen, base)
            elif mid_merge(_dir(instance, repo)):
                _record(instance, screen, repo, base)  # a merge already in progress there is continued
    finally:
        _save_screen(res, screen)


def _is_repo(path: str) -> bool:
    """A repo of its own: a member not checked out has no ``.git``, and git run there would act on the root."""
    return os.path.exists(os.path.join(path, ".git"))


def _repos(instance: Instance) -> list[str]:
    """Each repo a session may move: the ones that conflict, and every member checked out (``repos.sh sync`` merges
    each member's base, the clean ones too). Members before the root."""
    members = [m for m in submodule_paths(instance.worktree_path) if _is_repo(_dir(instance, m))]
    return sorted({repo for repo, _ in _targets(instance)} | set(members), key=lambda r: (r == ".", r))


def _heads(instance: Instance, repos) -> dict[str, str]:
    """Each repo's HEAD now: what abandon resets to."""
    return {repo: _head(_dir(instance, repo)) for repo in repos if _is_repo(_dir(instance, repo))}


def _unpushed(path: str, branch: str) -> int:
    """How many commits on ``branch`` (when it is checked out in ``path``) no ``origin`` ref has: ``repos.sh push``
    would push them with the screen's merge."""
    code, out, _ = _git(path, "symbolic-ref", "-q", "--short", "HEAD")
    if code != 0 or out.strip() != branch:
        return 0
    code, out, _ = _git(path, "rev-list", "--count", "HEAD", "--not", "--remotes=origin")
    return int(out.strip()) if code == 0 and out.strip().isdigit() else 0


def open_screen(instance: Instance, *, by: str, again: bool = False) -> dict:
    """Open the screen on ``instance``'s pause: a new session that starts the merge, or the open one (its merges
    carried on). ``again``: after a push the machine still read ``conflict`` (the base moved again): merge it once more."""
    _check(instance)
    with _locked(instance):
        res = session(instance)
        if res is None:
            dirty, ahead = [], []
            for repo, _ in _targets(instance):
                path = _dir(instance, repo)
                code, out, _ = _git(path, "status", "--porcelain", "--untracked-files=no", "--ignore-submodules=all")
                if code != 0 or (out.strip() and not mid_merge(path)):
                    dirty.append("the root" if repo == "." else repo)
            if dirty:
                raise MergeRefused(f"uncommitted changes in {', '.join(dirty)}: commit or stash them in the worktree first")
            for repo in sorted({".", *_repos(instance)}, key=lambda r: (r == ".", r)):
                if n := _unpushed(_dir(instance, repo), instance.branch):
                    ahead.append(f"{'the root' if repo == '.' else repo} ({n})")
            if ahead:
                raise MergeRefused(f"commits on {instance.branch} not pushed yet in {', '.join(ahead)}: the save would "
                                   "push them with the merge. Push them (or reset them away) in the worktree first")
            heads = _heads(instance, _repos(instance))
            with transaction.atomic():
                locked = Instance.objects.select_for_update().get(pk=instance.pk)
                if session(locked) is None and (why := refusal(locked)):
                    raise MergeRefused(why)
                res = Resolution.objects.create(
                    project=locked.project, instance=locked, issue_key=locked.issue_key,
                    worktree_path=locked.worktree_path, status="resolving", by="hand", started_by=by[:40],
                    conflict=machine_conflict(locked)[:500], sensitive=conflict_sensitive(locked),
                    screen={"heads": heads, "repos": {}, "synced": False, "pushed": ""})
                emit("resolution.started", res, {"key": res.issue_key, "by": by, "screen": True})
        screen = dict(res.screen or {})
        screen.setdefault("repos", {})
        if again:
            if any(mid_merge(_dir(instance, r)) for r in screen["repos"]):
                raise MergeRefused("a merge is still in progress here: save it first")
            for entry in screen["repos"].values():
                entry.update(committed="", files={}, merged=False)
            # What was pushed stays: abandon from here goes back to these heads, never behind the pushed merge.
            heads = _heads(instance, set(screen.get("heads", {})) | set(screen["repos"]) | set(_repos(instance)))
            screen.update(synced=False, pushed="", heads=heads)
            _save_screen(res, screen, "")
        try:
            _start_merges(instance, res, screen)
        except MergeFailed as exc:
            _save_screen(res, screen, str(exc))
            raise
    return state(instance)


# --- the files --------------------------------------------------------------------------------------


def _session_file(instance: Instance, repo: str, file: str) -> tuple[Resolution, dict, str]:
    res = session(instance)
    if res is None:
        raise MergeRefused("no merge is open on the screen for this worktree")
    entry = (res.screen or {}).get("repos", {}).get(repo)
    if entry is None or file not in entry.get("files", {}):
        raise MergeRefused(f"{file} isn't one of this merge's conflicted files in {'the root' if repo == '.' else repo}")
    return res, entry, _dir(instance, repo)


def read_file(instance: Instance, repo: str, file: str) -> dict:
    """One conflicted file: its stages from git (``:1:`` base, ``:2:`` ours, ``:3:`` theirs) and the result as the
    worktree has it (git's markers, or what was saved). A file the screen can't show says why (``reason``)."""
    _res, entry, path = _session_file(instance, repo, file)
    stages = _stages(path, file)
    resolved = not stages
    kind = entry["files"][file] if resolved else kind_of(path, file)
    out = {"repo": repo, "path": file, "kind": kind, "reason": NOT_TEXT.get(kind, ""), "resolved": resolved,
           "base": None, "ours": None, "theirs": None, "result": None,
           "labels": {"ours": instance.branch, "theirs": f"origin/{entry.get('base') or ''}"},
           "worktree": path, "commands": []}
    if kind != "text":
        out["commands"] = commands(path, file, kind)
        return out
    if resolved:  # staged already: the stages are gone, so read the merge's own commits (its parents, once committed)
        ours, theirs = ("HEAD", "MERGE_HEAD") if mid_merge(path) or not entry.get("committed") else \
            (f"{entry['committed']}^1", f"{entry['committed']}^2")
        code, mb, _ = _git(path, "merge-base", ours, theirs)
        revs = {"base": mb.strip() if code == 0 else "", "ours": ours, "theirs": theirs}
        for name, rev in revs.items():
            if rev:
                out[name] = _text(_git_bytes(path, "cat-file", "blob", f"{rev}:{file}"))[0]
    else:
        for name, n in (("base", 1), ("ours", 2), ("theirs", 3)):
            if n in stages:
                out[name] = _text(_git_bytes(path, "cat-file", "blob", stages[n][1]))[0]
    try:
        with open(os.path.join(path, file), "rb") as handle:
            out["result"] = _text(handle.read(MAX_BYTES + 1))[0]
    except OSError:
        out["result"] = None
    return out


def write_file(instance: Instance, repo: str, file: str, text: str, *, by: str) -> dict:
    """The user's result for one file: written to the worktree and staged (``git add``). Refused while it still has
    a conflict marker, or for a file the screen can't show."""
    _check(instance)
    if not isinstance(text, str):
        raise MergeRefused("text must be a string")
    with _locked(instance):
        _res, entry, path = _session_file(instance, repo, file)
        if not mid_merge(path):  # committed already: an edit now would stay staged outside any commit, never pushed
            raise MergeRefused(f"{file}: the merge in {'the root' if repo == '.' else repo} is committed already, "
                               "so its files can't change here (Abandon starts over)")
        kind = kind_of(path, file) if _stages(path, file) else entry["files"][file]
        if kind != "text":
            raise MergeRefused(f"{file}: {NOT_TEXT[kind]}")
        data = text.encode("utf-8")
        if len(data) > MAX_BYTES:
            raise MergeRefused(f"{file}: the result is larger than {MAX_BYTES // 1024} KB")
        if found := MARKER_RE.search(text):
            line = text.count("\n", 0, found.start()) + 1
            raise MergeRefused(f"{file} still has a conflict marker on line {line}: resolve every hunk first")
        target = os.path.realpath(os.path.join(path, file))
        if not target.startswith(os.path.realpath(path) + os.sep):
            raise MergeRefused(f"{file} isn't inside the repo")
        with open(target, "wb") as handle:
            handle.write(data)
        code, out, err = _git(path, "add", "--", file)
        if code != 0:
            raise MergeFailed(f"git add {file} failed: {_said(code, out, err)}")
    return state(instance)


# --- save and abandon -------------------------------------------------------------------------------


def _oid(path: str, rev: str) -> str:
    code, out, _ = _git(path, "rev-parse", "-q", "--verify", rev)
    return out.strip() if code == 0 else ""


def kept(path: str, file: str, branch: str, base: str) -> str:
    """What the staged result of ``file`` kept, for the merge's message (the resolution review reads it): this
    branch's side, the base's, neither (deleted), or an edit (both sides, or new text). By object id, so a binary
    file or a member pointer resolved in the worktree reads the same."""
    staged = _oid(path, f":0:{file}")
    if not staged:
        return "deleted"
    if staged == _oid(path, f"HEAD:{file}"):
        return f"kept ours ({branch})"
    if staged == _oid(path, f"MERGE_HEAD:{file}"):
        return f"kept theirs (origin/{base})"
    return "edited: both sides combined, or new text"


def _commit(instance: Instance, res: Resolution, repo: str, entry: dict, by: str) -> str:
    path = _dir(instance, repo)
    files = sorted(entry.get("files", {}))
    base = entry.get("base") or "the base"
    lines = "".join(f"- {f}: {kept(path, f, instance.branch, base)}\n" for f in files)
    message = COMMIT_MESSAGE.format(key=instance.issue_key, base=base, n=len(files), by=by, res=res.pk, files=lines)
    code, out, err = _commit_with_message(path, message)
    if code != 0:
        raise MergeFailed(f"the commit in {'the root' if repo == '.' else repo} failed: {_said(code, out, err)}")
    return _head(path)


def _commit_with_message(path: str, message: str) -> tuple[int | None, str, str]:
    """``git commit -F <file>``: the message from a temp file (``_run`` gives git no stdin)."""
    with tempfile.NamedTemporaryFile("w", suffix=".msg", delete=False) as handle:
        handle.write(message)
    try:
        return _git(path, "commit", "-q", "-F", handle.name)
    finally:
        os.unlink(handle.name)


def save(instance: Instance, *, by: str) -> dict:
    """Commit each resolved merge, merge the next member while one conflicts, then push and read the machine
    (``repos.sh next``). Once it stops reading ``conflict``, its resolution review runs (``resolutions.lifted``)."""
    from django.conf import settings

    from .conflicts import check_instance, live_instances

    _check(instance)
    with _locked(instance):
        res = session(instance)
        if res is None:
            raise MergeRefused("no merge is open on the screen for this worktree")
        screen = dict(res.screen or {})
        repos = screen.get("repos", {})
        left = {repo: unmerged(_dir(instance, repo)) for repo in repos if mid_merge(_dir(instance, repo))}
        if open_files := [f"{'the root' if r == '.' else r}: {', '.join(files)}" for r, files in left.items() if files]:
            raise MergeRefused(f"still unresolved: {'; '.join(open_files)}")
        try:
            for repo in sorted(left, key=lambda r: (r == ".", r)):  # members first: the root may point at them
                repos[repo]["committed"] = _commit(instance, res, repo, repos[repo], by)
            if any(r != "." for r in repos) and not screen.get("synced"):
                _sync(instance, screen)  # the next member merges, and may conflict too
                if not screen["synced"]:
                    _save_screen(res, screen, "")
                    return state(instance)
            code, out, err = _run(["bash", str(settings.JSW_REPOS_SH), "push", "--branch", instance.branch],
                                  instance.worktree_path, PUSH_TIMEOUT_S)
            if code != 0:
                values = parse_values(out)
                raise MergeFailed(f"repos.sh push failed: {values.get('error') or _said(code, out, err)}")
        except MergeFailed as exc:
            _save_screen(res, screen, str(exc))
            raise
        screen["pushed"] = timezone.now().isoformat()
        with transaction.atomic():  # emit is called last in its transaction (AGENTS.md)
            _save_screen(res, screen, "")
            emit("resolution.pushed", res, {"key": res.issue_key, "by": by,
                                            "commits": {r: e.get("committed") for r, e in repos.items() if e.get("committed")}})
    # The machine decides the pause, never this module: its lift moves the session to its review (resolutions.lifted).
    found = check_instance(instance, [o for o in live_instances(instance.project) if o.pk != instance.pk], read=True)
    if not found.get("machine_error"):
        lift_pushed(instance)
    instance.refresh_from_db()
    res.refresh_from_db()
    if found.get("machine_error"):
        Resolution.objects.filter(pk=res.pk, status="resolving").update(
            error=f"pushed, but the machine couldn't be read: {found['machine_error']}. Refresh reads it again"[:2000])
    elif (still := machine_conflict(instance)) and res.status == "resolving":
        Resolution.objects.filter(pk=res.pk).update(
            error=f"pushed, but the machine still reads conflict: {still}. Merge the base again"[:2000])
    return state(instance)


def lift_pushed(instance: Instance) -> None:
    """After a machine read: a pushed session the machine no longer reads ``conflict`` for is the hand resolution, so
    its review runs (``resolutions.lifted``). ``machine.read_next`` does that only when ``known`` moves, and the
    machine may have lifted while the session was still mid-merge (a sync or a Refresh read it then, and ``lifted``
    left the session to its save): the save's own read, or Read again, then moves nothing. Still the machine's own
    answer (``MachineAnswer.known``), never the app's reading of the merge."""
    from .machine import LIFTS, answer_of
    from .resolutions import lifted

    instance.refresh_from_db()
    res = session(instance)
    answer = answer_of(instance.project, instance.issue_key) if instance.issue_key else None
    if res is None or not (res.screen or {}).get("pushed") or answer is None or answer.known not in LIFTS:
        return
    if any(mid_merge(path) for path in repo_dirs(instance, res)):
        return
    lifted(instance.pk, res.conflict or answer.known_reason)


def _on_origin(path: str, branch: str) -> tuple[bool, str]:
    """Whether ``path``'s HEAD is on ``origin/<branch>`` already, after a fetch: ``(on, problem)``. A save whose
    ``repos.sh push`` failed part way pushed the members before the root, so a member's merge can be on GitHub while
    the session reads unpushed. A fetch that fails is a problem, never "not pushed"."""
    code, out, err = fetch_again(lambda: _git(path, "fetch", "-q", "--no-recurse-submodules", "origin",
                                               timeout=PUSH_TIMEOUT_S), lambda r: r[2])
    if code != 0:
        return False, f"git fetch origin failed: {_said(code, out, err)}"
    if not _oid(path, f"refs/remotes/origin/{branch}"):
        return False, ""  # the branch isn't on origin: nothing of it was pushed
    code, out, err = _git(path, "merge-base", "--is-ancestor", "HEAD", f"refs/remotes/origin/{branch}")
    if code not in (0, 1):
        return False, f"git merge-base failed: {_said(code, out, err)}"
    return code == 0, ""


def abandon(instance: Instance, *, by: str) -> dict:
    """Leave the worktree as the session found it: ``git merge --abort`` in each repo mid-merge, and the session's
    commits nobody pushed reset away (``git reset --keep``). What was pushed stays: the session's pushed heads (Merge
    again), and a repo whose HEAD is on ``origin/<branch>`` already (a push that failed after it), which the result
    names."""
    instance_guard.refuse("abandon a merge on the merge screen", key=instance.issue_key)
    with _locked(instance):
        res = session(instance)
        if res is None:
            raise MergeRefused("no merge is open on the screen for this worktree")
        screen = res.screen or {}
        problems, kept_pushed = [], []
        for repo in sorted(set(screen.get("repos", {})) | set(screen.get("heads", {}))):
            path = _dir(instance, repo)
            name = "the root" if repo == "." else repo
            if mid_merge(path):
                code, out, err = _git(path, "merge", "--abort")
                if code != 0:
                    problems.append(f"{name}: git merge --abort failed: {_said(code, out, err)}")
                    continue
            before = screen.get("heads", {}).get(repo, "")
            if before and not screen.get("pushed") and _head(path) != before:
                code, _, _ = _git(path, "merge-base", "--is-ancestor", before, "HEAD")
                if code == 0:
                    on, problem = _on_origin(path, instance.branch)
                    if problem:
                        problems.append(f"{name}: {problem}")
                    elif on:
                        kept_pushed.append(f"{name} at {_head(path)[:12]}")
                    else:
                        code, out, err = _git(path, "reset", "-q", "--keep", before)
                        if code != 0:
                            problems.append(f"{name}: git reset --keep failed: {_said(code, out, err)}")
        if problems:
            _save_screen(res, dict(screen), "; ".join(problems))
            raise MergeFailed("; ".join(problems))
        error = f"abandoned on the merge screen by {by}"
        if kept_pushed:
            error += (f"; kept {', '.join(kept_pushed)}, not reset: on origin/{instance.branch} already "
                      "(the save's push stopped after it)")
        with transaction.atomic():
            row = Resolution.objects.select_for_update().get(pk=res.pk)
            if row.status != "resolving":
                return state(instance)
            row.status, row.error, row.finished = "abandoned", error[:2000], timezone.now()
            row.save(update_fields=["status", "error", "finished"])
            emit("resolution.finished", row, {"key": row.issue_key, "status": "abandoned", "by": by})
    return state(instance)


# --- what the screen shows ------------------------------------------------------------------------------


def state(instance: Instance) -> dict:
    """The screen: the open session (or none), each repo of its merge with its files (``unresolved`` while git still
    reads it unmerged), whether it can be saved, and why the screen can't act now."""
    from . import conflicts, resolutions

    instance.refresh_from_db()
    res = session(instance)
    repos = []
    for repo, entry in sorted(((res.screen or {}).get("repos", {}) if res else {}).items(),
                              key=lambda item: (item[0] == ".", item[0])):
        path = _dir(instance, repo)
        merging = mid_merge(path)
        still = set(unmerged(path)) if merging else set()
        files = [{"path": f, "kind": kind, "reason": NOT_TEXT.get(kind, ""),
                  "resolved": f not in still} for f, kind in sorted(entry.get("files", {}).items())]
        if not files and not merging and not entry.get("committed") and entry.get("merged"):
            continue  # a member sync merged clean: nothing to show
        # waiting: a member whose merge starts once the one before it is saved (sync stops at the first conflict)
        repos.append({"repo": repo, "base": entry.get("base", ""), "merging": merging, "files": files,
                      "committed": entry.get("committed", ""), "waiting": not entry.get("merged")})
    pushed = bool(res and (res.screen or {}).get("pushed"))
    open_files = sum(1 for r in repos for f in r["files"] if not f["resolved"])
    return {
        "issue_key": instance.issue_key, "branch": instance.branch, "worktree": instance.worktree_path,
        "session": resolutions.payload(res),
        # An instance's app never writes to the real world (JSW-126): the screen shows, its actions off, saying why.
        "read_only": instance_guard.refusal("resolve a merge", key=instance.issue_key),
        "refusal": refusal(instance),
        "repos": repos,
        "unresolved": open_files,
        "can_save": res is not None and open_files == 0 and (not pushed or any(r["merging"] for r in repos)),
        "pushed": pushed,
        "error": res.error if res else "",
        "merge": conflicts.summary(instance),
    }
