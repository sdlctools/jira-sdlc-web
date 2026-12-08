"""A reviewer run's verdict, read from its record (JSW-87: the plugin's stories-spec.md §10, §17 step 3a).

The reviewer records its verdict as the ``jsw/review`` GitHub commit status on each open PR head of the set
(``repos.sh record review``); its report's ``APPROVED — `` line is no longer parsed here. At a reviewer run's end the
app reads that status on each head the run ended on (``Run.heads``: each repo's ``origin/<branch>`` tip in its
worktree), one GraphQL query per head through ``gh.sh`` (the viewer, the PAT's account, comes with it), never
``statusCheckRollup``.

**A merge by policy** (``app_approval``, review run 571, the user's decision) asks the same of the approval on each
open PR's head: it names a reviewer run the app started for the issue. The user's own Merge takes any approval.

A record counts when it is valid (``core.machine.parse_record``: its context, version and shape, the state agreeing
with the text, posted by the PAT's account) **and**, the app's own check, names a reviewer run the app started for that
issue (``run app:<id>``): a ``session:`` record, or one naming another issue's run, is a look-alike here. Then, over
the heads that carry one:

| what the heads carry | the run's outcome |
| -- | -- |
| any look-alike | ``record_invalid`` (the machine's ``stopped code=record-invalid``) |
| any changes requested | ``changes_requested`` |
| approvals only | ``approved``; ``Run.heads`` keeps only the approved heads, so a PR whose head carries no record is one the approval doesn't cover (the landing refuses it) |
| none | no verdict |

**Reads after writes:** GitHub can answer the older status right after a write. A run that recorded expects a record
naming itself; until one shows on some head, the heads are read again (``STALE_READS`` times, ``STALE_WAIT_S`` apart)
before the answer is taken as it stands.
"""

import json
import logging
import os
import re
import subprocess
import time

from . import landing
from .machine import REVIEW_CONTEXT, parse_record, record_run
from .models import Run

log = logging.getLogger(__name__)

STALE_READS = 3
STALE_WAIT_S = 2.0
SLUG_RE = re.compile(r"github\.com[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?/?$")


class RecordUnreadable(RuntimeError):
    pass


def slug_of(url: str) -> str:
    """``owner/name`` of a github.com remote URL (ssh, scp-like or https); "" for anything else."""
    m = SLUG_RE.search((url or "").strip())
    return f"{m.group(1)}/{m.group(2)}" if m else ""


def repo_slug(worktree: str, repo: str) -> str:
    """The GitHub slug of ``repo`` (``.`` the root, else a member's path) in ``worktree``, from its ``origin``."""
    path = worktree if repo == "." else os.path.join(worktree, repo)
    try:
        url = subprocess.run(["git", "-C", path, "remote", "get-url", "origin"], capture_output=True, text=True,
                             timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return slug_of(url)


def status_query(slug: str, sha: str) -> str:
    """The GraphQL query for one commit's ``jsw/review`` (``contracts/gh.txt``'s ``review-status`` case)."""
    owner, _, name = slug.partition("/")
    return (f'query {{ viewer {{ login }} repository(owner: "{owner}", name: "{name}") {{ object(oid: "{sha}") {{ '
            f'... on Commit {{ status {{ context(name: "{REVIEW_CONTEXT}") {{ state description createdAt creator '
            f'{{ login }} }} }} }} }} }} }}')


def read_status(project, slug: str, sha: str) -> tuple[str, dict | None]:
    """``(viewer, status)`` for ``sha`` in ``slug``: the PAT's login, and the newest ``jsw/review`` on that commit as
    ``{context, state, description, created, creator}``, or None when it has none. :class:`RecordUnreadable` when
    GitHub couldn't answer completely (a non-zero exit, GraphQL ``errors``, a non-JSON answer): unknown, never none.

    The plugin's contract: ``contract: gh`` in gh.sh, the ``review-status`` case of ``contracts/gh.txt``.
    """
    code, out, err = landing.gh(project, "api", "graphql", "-f", f"query={status_query(slug, sha)}")
    try:
        answer = json.loads(out or "null")
    except json.JSONDecodeError:
        answer = None
    if code != 0 or not isinstance(answer, dict) or answer.get("errors") or not isinstance(answer.get("data"), dict):
        why = (err or "").strip().splitlines()[:1] or [str((answer or {}).get("errors") or "no answer")[:200]]
        raise RecordUnreadable(f"{slug}@{sha[:12]}: {why[0]}")
    data = answer["data"]
    viewer = str((data.get("viewer") or {}).get("login") or "")
    context = ((((data.get("repository") or {}).get("object") or {}).get("status") or {}).get("context"))
    if not context:
        return viewer, None
    return viewer, {"context": REVIEW_CONTEXT, "state": str(context.get("state") or "").lower(),
                    "description": str(context.get("description") or ""), "created": str(context.get("createdAt") or ""),
                    "creator": str((context.get("creator") or {}).get("login") or "")}


def reviewer_named(project_id: int, key: str, description: str) -> int | None:
    """The reviewer run this app started for ``key`` (in its project) that the record names (``run app:<id>``), or
    None: a ``session:`` record, another issue's run, or a run of another kind."""
    named = record_run(description)
    if named is None or named[0] != "app" or not named[1].isdigit():
        return None
    return Run.objects.filter(pk=int(named[1]), project_id=project_id, kind="reviewer",
                              issue_key=key).values_list("pk", flat=True).first()


def started_here(run: Run, description: str) -> bool:
    """The record names a reviewer run this app started for ``run``'s issue, in its project."""
    return reviewer_named(run.project_id, run.issue_key, description) is not None


def head_sha(project, slug: str, head: str) -> str:
    """The full sha of a head ``repos.sh next`` names by its first 12 hex (GitHub's commit read: GraphQL's ``oid``
    takes a full one). :class:`RecordUnreadable` when GitHub can't say."""
    code, out, err = landing.gh(project, "api", f"repos/{slug}/commits/{head}", "--jq", ".sha")
    sha = (out or "").strip()
    if code != 0 or not re.fullmatch(r"[0-9a-f]{40}", sha) or not head or not sha.startswith(head):
        raise RecordUnreadable(f"{slug}@{head or '-'}: {(err or '').strip()[:200] or 'no such commit'}")
    return sha


def app_approval(project, key: str, rows: list[dict]) -> tuple[str, list[int]]:
    """A merge by policy's approval (review run 571, finding 5, the user's decision): each open PR's head (``rows``:
    ``slug``, ``number``, ``head`` as ``repos.sh next`` names them) carries a valid ``jsw/review`` approval naming a
    reviewer run this app started for ``key``. ``("", the runs' ids)``, or ``(why not, [])``. The user's own Merge
    (and ``user.sh merge``) never asks this: ``repos.sh merge`` takes any approval recorded on the heads."""
    runs = []
    for row in rows:
        pr = f"{row['slug']}#{row['number']}"
        try:
            sha = head_sha(project, row["slug"], row.get("head") or "")
            viewer, status = read_status(project, row["slug"], sha)
        except RecordUnreadable as exc:
            return f"{pr}'s jsw/review can't be read, so no approval of the app's reviewer is known: {exc}", []
        if status is None or parse_record(status, viewer) != "approved":
            return (f"{pr} on {row['head']} carries no jsw/review approval of its own (a landing PR on lander "
                    "commits is the user's Merge to finish)"), []
        run = reviewer_named(project.pk, key, status["description"])
        if run is None:
            return (f"{pr} on {row['head']}: its approval ({status['description']}) is no reviewer run of the app for "
                    f"{key}: a merge by policy needs one (the user's Merge accepts any approval)"), []
        runs.append(run)
    return "", sorted(set(runs))


def read_heads(run: Run, heads: dict) -> dict:
    """``{repo: (sha, verdict, status)}`` for the heads that carry a ``jsw/review``: verdict ``approved``,
    ``changes-requested`` or ``invalid`` (the contract's rules and :func:`started_here`)."""
    found = {}
    for repo, sha in sorted(heads.items()):
        slug = repo_slug(run.checkout_path, repo)
        if not slug:
            raise RecordUnreadable(f"{'the root' if repo == '.' else repo}: its origin isn't a github.com remote")
        viewer, status = read_status(run.project, slug, sha)
        if status is None:
            continue
        verdict = parse_record(status, viewer)
        if verdict != "invalid" and not started_here(run, status["description"]):
            verdict = "invalid"
        found[repo] = (sha, verdict, status)
    return found


def review_outcome(run: Run, heads: dict, *, sleep=time.sleep) -> tuple[str, str, dict]:
    """``(outcome, marker, heads)`` of a reviewer run ending on ``heads`` (the table above). ``marker`` is the record's
    description (or why there is none); ``heads`` what the verdict covers."""
    if not heads:
        return "", "", heads
    mine = ("app", str(run.pk))
    found: dict = {}
    for attempt in range(STALE_READS):
        try:
            found = read_heads(run, heads)
        except RecordUnreadable as exc:
            log.warning("run %s: its jsw/review records can't be read: %s", run.pk, exc)
            return "", f"jsw/review unreadable: {exc}", heads
        if any(record_run(status["description"]) == mine for _, _, status in found.values()) or attempt == STALE_READS - 1:
            break
        sleep(STALE_WAIT_S)
    if not found:
        return "", "", heads
    label = lambda repo: "the root" if repo == "." else repo  # noqa: E731
    bad = [(repo, sha, s) for repo, (sha, v, s) in sorted(found.items()) if v == "invalid"]
    if bad:
        repo, sha, s = bad[0]
        return "record_invalid", f"jsw/review on {label(repo)} {sha[:12]} isn't a record of this app: {s['description']}"[:500], heads
    asked = [(repo, s) for repo, (_, v, s) in sorted(found.items()) if v == "changes-requested"]
    if asked:
        return "changes_requested", asked[0][1]["description"], heads
    approved = {repo: sha for repo, (sha, _, _) in found.items()}
    return "approved", next(iter(s for _, (_, _, s) in sorted(found.items())))["description"], approved
