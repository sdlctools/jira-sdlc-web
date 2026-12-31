"""The scratch rows of docs/qa/JSW-179.md: eight approved issues whose landings got no answer from GitHub, in a project of
their own on an instance. Every word on them is the app's own: each landing is run by core/landing.py's run_landing, on the
answers the plugin prints (its contracts/repos-merge.txt), without its pauses. Nothing merges, and nothing asks GitHub or Jira
(the instance runs repos.sh and gh.sh from this folder). Fed to ``manage.py shell`` with ``QA`` naming the scratch folder;
running it again starts the data over."""

import os
import pathlib
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from core import landed_stops, liveness
from core import landing as landings
from core.models import Instance, JiraIssue, Landing, MachineAnswer, Project, Run

assert settings.JSW_INSTANCE, "only on an instance"
assert "docs/qa/JSW-179" in str(settings.JSW_REPOS_SH), "start the instance with the stand-ins first (Setup, step 1)"
Q, NOW = os.environ["QA"], timezone.now()


def plugin_said(name, n):
    """What the plugin prints there, about CHK-<n>: its member's PR qa/app#1<n>, the workspace's qa/parent#<n>."""
    text = (pathlib.Path(str(settings.JSW_PLUGIN_ROOT)) / "skills/_shared/contracts/repos-merge.txt").read_text()
    said = text.split(f"=== {name}\n")[1].split("\nexit=")[0]
    for theirs, ours in (("XX-5", f"CHK-{n}"), ("acme/parent#4", f"qa/parent#{n}"), ("acme/app#11 0123456789ab", f"qa/app#1{n} bbbbbbbbbbbb"),
                         ("acme/app#11", f"qa/app#1{n}"), ("acme/parent", "qa/parent"), ("acme/app", "qa/app"),
                         ("fatal: injected", "no answer from GitHub in 30 s")):
        said = said.replace(theirs, ours)
    return said + "\n"


class Stop(BaseException):
    """The landing of CHK-1 stays in its third pause, and CHK-8's worker is gone in its first: run_landing ends no row on it."""


def merged(n):  # the call that lands what is left
    return f"key=CHK-{n}\nlanded=2aaaaaaaaaaa\nmerged=. qa/parent#{n} 0123456789ab\ndid=jira CHK-{n} ready-for-done\nstate=merged\n"


SILENT = [(4, "merge-unread")] * 9
ISSUES = {  # what each call of repos.sh merge answers, in order: (exit, a case of the contract or the text itself)
    1: ("Merged one, then silence: it is asking again", [(4, "merge-partly-unknown"), *SILENT]),
    2: ("A merge whose answer came too late", [(4, "merge-unanswered"), (0, merged(2))]),
    3: ("Merged one, and GitHub never answers again", [(4, "merge-partly-unknown"), *SILENT]),
    4: ("A merge asked for, and GitHub never answers", [(4, "merge-unanswered"), *SILENT]),
    5: ("Somebody else merged another commit meanwhile", [(4, "merge-unanswered"), *SILENT]),
    6: ("GitHub never answers at all", SILENT),
    7: ("A person merged the whole set while it waited", [(4, "merge-unread"), (0, "key=CHK-7\nlanded=-\nstate=merged\n")]),
    8: ("The app restarted while it waited, and a person merged one", SILENT),
}
project, _ = Project.objects.get_or_create(slug="qa-checks", defaults={"name": "QA checks", "repo_path": f"{Q}/repo", "jira_key": "CHK"})
for rows in (Landing, Run, MachineAnswer):
    rows.objects.filter(project=project).delete()

answers, pauses, really_run = [], [], landings._run


def run(argv, *args, **kwargs):  # repos.sh merge answers from the list above; every other call goes to this folder's stand-ins
    if "merge" not in argv:
        return really_run(argv, *args, **kwargs)
    code, said = answers.pop(0)
    return code, said, ""


def pause(beat, until, waiting_for):
    pauses.append(waiting_for)
    if (landing.issue_key, len(pauses)) in (("CHK-1", 3), ("CHK-8", 1)):
        raise Stop


landings._run, landings._pause = run, pause
landings.refusal = lambda instance: ""  # an instance merges nothing (JSW-126), and these merge nothing: the answers are played
landings.recheck, landings.base_tips = lambda landing, progress: None, lambda landing, merged, progress: []
landed_stops.stop_landed = lambda project, key: None
for n, (title, calls) in ISSUES.items():
    key = f"CHK-{n}"
    JiraIssue.objects.update_or_create(project=project, key=key, defaults={"summary": title, "status": "In Review", "type": "Task"})
    row, _ = Instance.objects.update_or_create(project=project, worktree_path=f"{Q}/worktree-{key}", defaults={
        "kind": "issue", "branch": f"feature/{key}", "issue_key": key, "state": "no_stack", "checked_at": NOW})
    review = Run.objects.create(project=project, kind="reviewer", instance=row, issue_key=key, requested_by="ada", checkout_path=row.worktree_path,
                                status="done", outcome="approved", marker="APPROVED — ready to merge", started=NOW - timedelta(minutes=50),
                                finished=NOW - timedelta(minutes=40), exit_code=0)
    Run.objects.filter(pk=review.pk).update(created=NOW - timedelta(minutes=50))
    landing = Landing.objects.create(project=project, instance=row, issue_key=key, worktree_path=row.worktree_path, requested_by="ada", status="queued")
    answers[:] = [(code, said if "\n" in said else plugin_said(said, n)) for code, said in calls]
    pauses.clear()
    try:
        landings.run_landing(landing.pk)
    except Stop:  # nobody beats for this row, and a quiet one is found lost after 45 s: its beat is a day ahead
        Landing.objects.filter(pk=landing.pk).update(heartbeat_at=timezone.now() + timedelta(days=1))
    if n == 8:  # its worker is gone: found lost as the app's own sweep finds it
        Landing.objects.filter(pk=landing.pk).update(heartbeat_at=NOW - timedelta(minutes=5))
        liveness.expire(Landing.objects.filter(pk=landing.pk))
    landing.refresh_from_db()
    print(f"\n{key} {landing.status}: {title}\n  error: {landing.error or '-'}")
    for step in landing.steps:
        print(f"  {step['step']}{'' if step['ok'] else ' (failed)'}: {step['detail']}")
print("\nqa-checks ready:", ", ".join(f"CHK-{n}" for n in ISSUES))
