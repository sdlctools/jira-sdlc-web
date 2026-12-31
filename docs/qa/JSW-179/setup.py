"""The scratch rows of docs/qa/JSW-179.md: three approved issues whose landings got no answer from GitHub, in a project of
their own on an instance. Nothing runs, and nothing asks GitHub or Jira (the instance runs repos.sh and gh.sh from this
folder). Fed to ``manage.py shell`` with ``QA`` naming the scratch folder; running it again starts the data over."""

import os
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from core.models import Instance, JiraIssue, Landing, MachineAnswer, Project, Run

assert settings.JSW_INSTANCE, "only on an instance"
assert "docs/qa/JSW-179" in str(settings.JSW_REPOS_SH), "start the instance with the stand-ins first (Setup, step 1)"
Q, NOW = os.environ["QA"], timezone.now()
SLOW = "fetch failed: no answer from GitHub in 30 s (qa/app): nothing done, run it again"
LOST = ("qa/app#11: no answer from GitHub in 30 s (qa/app), and GitHub doesn't show it as merged: it may still go through, "
        "run it again")
REST = ("fetch failed: no answer from GitHub in 30 s (qa/parent): qa/app#11 merged, the rest of the set isn't known: run it "
        "again")
PAUSES = (15, 30, 60, 120, 240)


def ago(minutes):
    return NOW - timedelta(minutes=minutes)


def again(n, why):  # the step core/landing.py writes before its nth pause
    return "again", f"asking again in {PAUSES[n - 1]} s, try {n + 1} of 6: {why.removesuffix(' run it again').rstrip(',:')}", True


LANDINGS = {
    1: ("A slow answer, and it asks again", "running", "", [], [again(1, SLOW), again(2, SLOW), again(3, SLOW)]),
    2: ("A merge whose answer came too late", "done", "", ["qa/app#11", "qa/parent#2"], [
        again(1, LOST), ("merge", "qa/app#11 merged (GitHub's answer didn't come in time)", True),
        ("land", "the lander's commit 2aaaaaaaaaaa", True), ("merge", "qa/parent#2 merged (0123456789ab)", True),
        ("merged", "repos.sh merge reads merged: jira CHK-2 ready-for-done", True)]),
    3: ("GitHub never answers", "failed", f"partly merged: qa/app#11 merged; still open: qa/parent#3. It stopped on: {REST} (asked 6 times)",
        ["qa/app#11"], [("merge", "qa/app#11 merged (0123456789ab)", True), *(again(n, REST) for n in range(1, 6)),
                        ("merge", f"{REST} (asked 6 times)", False)]),
}
project, _ = Project.objects.get_or_create(slug="qa-checks", defaults={"name": "QA checks", "repo_path": f"{Q}/repo", "jira_key": "CHK"})
for rows in (Landing, Run, MachineAnswer):
    rows.objects.filter(project=project).delete()
for n, (title, status, error, merged, steps) in LANDINGS.items():
    key = f"CHK-{n}"
    JiraIssue.objects.update_or_create(project=project, key=key, defaults={"summary": title, "status": "In Review", "type": "Task"})
    row, _ = Instance.objects.update_or_create(project=project, worktree_path=f"{Q}/worktree-{key}", defaults={
        "kind": "issue", "branch": f"feature/{key}", "issue_key": key, "state": "no_stack", "checked_at": NOW})
    review = Run.objects.create(project=project, kind="reviewer", instance=row, issue_key=key, requested_by="ada", checkout_path=row.worktree_path,
                                status="done", outcome="approved", marker="APPROVED — ready to merge", started=ago(50), finished=ago(40), exit_code=0)
    Run.objects.filter(pk=review.pk).update(created=ago(50))
    landing = Landing.objects.create(project=project, instance=row, issue_key=key, worktree_path=row.worktree_path, requested_by="ada",
                                     status=status, started=ago(12), finished=None if status == "running" else ago(3), merged=merged, error=error,
                                     # a day ahead: nobody beats for this row, and a quiet one is found lost after 45 s
                                     heartbeat_at=NOW + timedelta(days=1),
                                     steps=[{"step": s, "ok": ok, "detail": d[:500], "at": ago(10).isoformat()} for s, d, ok in steps])
    Landing.objects.filter(pk=landing.pk).update(created=ago(12))
print("qa-checks ready:", ", ".join(f"CHK-{n}" for n in LANDINGS))
