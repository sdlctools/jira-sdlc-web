"""Playgrounds (JSW-122, PG3a; the story JSW-119, idea 30): a worktree with no issue, live work first, an issue after.

A playground is an ``Instance`` of kind ``playground``: a name, its branch ``playground/<name>`` in the root and every
member, no ``issue_key``. The plugin makes it (``repos.sh playground <name>``, JSW-120) and says what it changed
(``repos.sh diff``); the app runs those and reads their lines, never deciding either itself.

| step | what |
| -- | -- |
| **New playground** (``new``) | the row, ``absent``, at a pending path (``pending:playground/<name>``: where the plugin puts the worktree is the project's ``WORKTREES_DIR``, in its ``.local.env``, which the app never reads), and its ``make`` op queued |
| the ``make`` op (``core.instance_ops.make_playground``) | ``repos.sh playground <name>`` in the main checkout: the worktree and branches and its instance (the project's ``./stack clone``, item 410), and the project's bootstrap run; the row takes the ``worktree=`` it printed; then ``./stack start --instance N`` (idempotent: a bootstrap that started it leaves it running), whose last line's URLs are the row's |
| Start, Stop | as any instance's |
| **Discard** (the ``wipe`` op) | never ``repos.sh remove-check``, which refuses a playground always (nothing of it is pushed): the API asks for ``confirm: true``, after the UI has shown what goes (``changes``: its commits per repo); then, with a stack under the stack contract (2, item 410), the main checkout's ``./stack discard <name> --confirm`` and the home removed; without one, every service stopped, the teardown and the release, ``git worktree remove --force`` (the members' git dirs are inside the worktree's own, and every playground commit in a member goes with them: the plugin's finding, JSW-120) and ``git branch -D playground/<name>`` in the main checkout; the row kept, ``wiped``. The confirm alone only while every repo is still on ``playground/<name>`` (``left_repos``): one ``repos.sh to-issue`` renamed runs ``remove-check`` as any worktree's. A row its make never told where its worktree is (cut off) takes the one it left (``leftover_worktree``) unless the plugin refused the make |
| its page (``changes``) | ``repos.sh diff`` in its worktree, read on request: one block per repo |

**Made outside the app** (item 410, item 376): a ``playground/<name>`` worktree with no row, from a terminal's ``repos.sh
playground`` or ``./stack clone``, gets the same row from the instances sync (``core.instances.adopt_playgrounds``), so its
page, chat, Convert to issue and Discard work on it; once its worktree is gone (``./stack discard`` from a terminal), the
sync marks the row ``gone``.

**Never the issue's**: the instances sync reads issue worktrees only (``feature|hotfix/<KEY>``); the machine, the merge
conflicts, the landing and the merge check go by ``issue_key`` (or ``kind="issue"``), which a playground has none of, and
no issue's skill runs in it (``setup_runs.queue_executor``). The sync keeps a made playground's state current
(``core.instances.sync_playgrounds``): ``./stack status`` as for an issue's row, and ``gone`` once its worktree is; the
issue rows' sync makes no row at a path a live playground holds (one ``repos.sh to-issue`` renamed is an issue branch's
now, and stays the playground's row until a Convert moves it, JSW-123).
"""

from __future__ import annotations

import os
import re

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import instance_guard
from .instances import _run
from .models import Instance, Project

NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")  # the plugin's own (repos.sh playground's PG_NAME_RE)
NAME_MAX = 50
BRANCH = "playground/{name}"
PENDING = "pending:"  # a row's worktree_path until its make has read where the plugin put it
DIFF_TIMEOUT_S = 60
PLAYGROUND_TIMEOUT_S = 900  # the fetches, the members' checkout and the project's bootstrap (it may start the stack)
# What a playground's Discard loses, said wherever it is asked (the UI's confirm, the API's refusal).
LOSES = ("its worktree and branch playground/{name} in every repo: nothing of a playground is pushed, so its commits "
         "(the members' too: their git dirs are inside the worktree's), its uncommitted work and anything else in a member's "
         "git dir (a stash, another branch: only the branch each repo has checked out is read) go with it")


class PlaygroundRefused(Exception):
    pass


def name_of(instance: Instance) -> str:
    """A playground's name: its branch's, ``playground/<name>``."""
    return instance.branch.removeprefix("playground/")


def made(instance: Instance) -> bool:
    """Whether its make has said where its worktree is (its path is a real one)."""
    return not instance.worktree_path.startswith(PENDING)


def name_refusal(name: str) -> str:
    if not isinstance(name, str) or not NAME_RE.fullmatch(name) or len(name) > NAME_MAX:
        return (f"invalid name {name!r}: lowercase letters, digits and single hyphens, starting and ending with a "
                f"letter or digit, {NAME_MAX} characters at most")
    return ""


def new(project: Project, name, *, by: str) -> Instance:
    """New playground: its row and its make op queued; :class:`PlaygroundRefused` (nothing made) when it can't be."""
    from .instance_ops import OpRefused, queue_op

    # A worktree of the project's checkout, and an instance of its own (JSW-126).
    instance_guard.refuse("make a playground", path=f"/projects/{project.slug}")
    if reason := name_refusal(name):
        raise PlaygroundRefused(reason)
    if not os.path.isdir(project.repo_path):
        raise PlaygroundRefused(f"no checkout at {project.repo_path}")
    branch = BRANCH.format(name=name)
    with transaction.atomic():
        Project.objects.select_for_update().filter(pk=project.pk).first()  # two News of one name: one row
        if project.instances.filter(kind="playground", branch=branch).exclude(state__in=Instance.RETIRED).exists():
            raise PlaygroundRefused(f"a playground named {name} is already here: pick another name, or discard it")
        instance = Instance.objects.create(project=project, kind="playground", branch=branch, state="absent",
                                           worktree_path=f"{PENDING}{branch}", checked_at=timezone.now())
        try:
            queue_op(instance, "make", by=by)
        except OpRefused as exc:
            raise PlaygroundRefused(str(exc)) from None
    return instance


# --- the plugin's lines --------------------------------------------------------------------------------------------


def parse_playground(stdout: str) -> dict:
    """``repos.sh playground``'s ``key=value`` lines (the last of a key winning): ``playground``, ``branch``, ``base``,
    ``worktree``, ``members`` (a list), ``instance`` (an int, None for ``-``), ``bootstrap``, ``urls`` (the bootstrap's
    ``{"urls": …}``, only http(s) ones; ``{}`` for ``-``), ``reason``, ``error``. Exit 0 ready, 3 made but not ready
    (``reason``), 1 refused (``error`` alone, nothing made).

    The plugin's contract: ``contract: repos-playground`` in ``repos.sh``, its cases in
    ``skills/_shared/contracts/repos-playground.txt`` (``core/tests/test_contracts.py``).
    """
    from .instance_ops import parse_urls

    values: dict[str, str] = {}
    for line in stdout.splitlines():
        key, sep, value = line.partition("=")
        if sep and key in ("playground", "branch", "base", "worktree", "members", "instance", "bootstrap", "urls",
                           "reason", "error"):
            values[key] = value.strip()
    inst = values.get("instance", "-")
    urls = values.get("urls", "-")
    return {
        "playground": values.get("playground", ""), "branch": values.get("branch", ""), "base": values.get("base", ""),
        "worktree": values.get("worktree", ""), "members": values.get("members", "").split(),
        "instance": int(inst) if inst.isdigit() else None, "bootstrap": values.get("bootstrap", ""),
        "urls": parse_urls(urls) if urls != "-" else {}, "reason": values.get("reason", ""),
        "error": values.get("error", ""),
    }


def parse_diff(stdout: str) -> list[dict]:
    """``repos.sh diff``'s blocks, one per repo (the root first): ``{repo, branch, base, changed, ahead, behind, commits:
    [{sha, subject}], files: [{status, path}], uncommitted: [{status, path}], error}``. A block that couldn't be read has
    its ``error`` (and what it read before it): unknown, never "no changes" (its ``changed`` is None).

    The plugin's contract: ``contract: repos-diff`` in ``repos.sh``, its cases in ``skills/_shared/contracts/repos-diff.txt``
    (``core/tests/test_contracts.py``).
    """
    blocks: list[dict] = []
    for line in stdout.splitlines():
        key, sep, value = line.partition("=")
        if not sep:
            continue
        if key == "repo":
            blocks.append({"repo": value, "branch": "", "base": "", "changed": None, "ahead": None, "behind": None,
                           "commits": [], "files": [], "uncommitted": [], "error": ""})
            continue
        if not blocks:
            continue
        block = blocks[-1]
        if key in ("branch", "base", "error"):
            block[key] = value
        elif key == "changed":
            block["changed"] = value == "yes"
        elif key in ("ahead", "behind"):
            block[key] = int(value) if value.isdigit() else None
        elif key == "commit":
            sha, _, subject = value.partition(" ")
            block["commits"].append({"sha": sha, "subject": subject})
        elif key == "file":
            status, _, path = value.partition("\t")
            block["files"].append({"status": status, "path": path})
        elif key == "uncommitted":
            block["uncommitted"].append({"status": value[:2].strip(), "path": value[3:]})
    for block in blocks:
        if block["error"]:
            block["changed"] = None
    return blocks


def changes(instance: Instance) -> dict:
    """What a playground (or any worktree) changed, per repo: ``repos.sh diff`` in its worktree, read now (local git
    only, no fetch). ``{repos, error, lost}``: ``error`` when the script couldn't run or a block couldn't be read (the
    blocks it read are kept); ``lost`` is what a Discard takes with it, said once here for the UI and the API alike."""
    lost = LOSES.format(name=name_of(instance)) if instance.kind == "playground" else ""
    if instance.retired:
        return {"repos": [], "error": instance.retired_refusal, "lost": lost}
    if not made(instance) or not os.path.isdir(instance.worktree_path):
        return {"repos": [], "error": "its worktree isn't made yet" if not made(instance) else "its worktree is gone",
                "lost": lost}
    code, out, err = _run(["bash", str(settings.JSW_REPOS_SH), "diff"], instance.worktree_path, DIFF_TIMEOUT_S)
    repos = parse_diff(out)
    error = ""
    if code is None:
        error = f"repos.sh diff timed out after {DIFF_TIMEOUT_S} s"
    elif code not in (0, 4) or not repos:
        error = (err.strip().splitlines() or [f"repos.sh diff exited {code}"])[-1][:300]
    elif code == 4:
        error = "; ".join(f"{b['repo']}: {b['error']}" for b in repos if b["error"])[:500]
    return {"repos": repos, "error": error, "lost": lost}


def left_repos(instance: Instance) -> tuple[list[str], str]:
    """The repos of a made playground's worktree no longer on ``playground/<name>`` (``["jira-sdlc-web: feature/…"]``),
    as ``repos.sh diff`` reads them now; ``([], error)`` when it can't say. A worktree ``repos.sh to-issue`` renamed (a
    CLI conversion, JSW-121; or a Convert run that failed after the rename) is an issue's work now: its Discard runs
    ``remove-check`` as any worktree's wipe, never the playground's confirm alone."""
    found = changes(instance)
    if found["error"] or not found["repos"]:
        return [], found["error"] or "repos.sh diff read no repo"
    return [f"{r['repo']}: {r['branch'] or 'no branch'}" for r in found["repos"] if r["branch"] != instance.branch], ""


def leftover_worktree(instance: Instance) -> tuple[str, str]:
    """The main checkout's worktree on ``playground/<name>`` (``git worktree list --porcelain``): what a make cut off
    (a timeout, a kill, a lost op) left before it could say where. ``(path, "")``, ``("", "")`` when none, ``("",
    error)`` when git can't tell."""
    main = instance.project.repo_path
    code, out, err = _run(["git", "-C", main, "worktree", "list", "--porcelain"], main, DIFF_TIMEOUT_S)
    if code != 0:
        return "", (err or out).strip()[:300] or ("timed out" if code is None else f"git worktree list exited {code}")
    path = ""
    for line in out.splitlines():
        if line.startswith("worktree "):
            path = line.removeprefix("worktree ")
        elif line == f"branch refs/heads/{instance.branch}" and path:
            return path, ""
    return "", ""


def lost_commits(found: dict) -> int:
    """How many commits a Discard would lose, as ``changes`` read them (a repo that couldn't be read counts none)."""
    return sum(len(r["commits"]) for r in found["repos"])


def brief(instance: Instance) -> dict:
    """A playground's row as /active and the project's list show it."""
    from .instance_ops import op_payload

    return {
        "id": instance.pk, "name": name_of(instance), "branch": instance.branch,
        "project": {"slug": instance.project.slug, "name": instance.project.name},
        "worktree_path": instance.worktree_path if made(instance) else "", "n": instance.n, "state": instance.state,
        "urls": instance.urls, "created": instance.created,
        "last_op": op_payload(instance.ops.order_by("-created", "-pk").first()),
    }


def active() -> list[dict]:
    """Every project's live playgrounds, newest first (/active's section)."""
    rows = (Instance.objects.filter(kind="playground").exclude(state__in=Instance.RETIRED)
            .select_related("project").order_by("-created", "-pk"))
    return [brief(row) for row in rows]
