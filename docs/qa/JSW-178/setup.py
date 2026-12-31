"""The scratch rows of docs/qa/JSW-178.md: five approved issues and a landing that stopped, in a project of their own on an
instance. Nothing runs, and nothing asks GitHub or Jira (the instance runs repos.sh and gh.sh from this folder). Fed to
``manage.py shell`` with ``QA`` naming the scratch folder; running it again starts the data over."""

import os
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from core.models import Instance, JiraIssue, Landing, MachineAnswer, Project, Run

assert settings.JSW_INSTANCE, "only on an instance"
assert "docs/qa/JSW-178" in str(settings.JSW_REPOS_SH), "start the instance with the stand-ins first (Setup, step 1)"
Q, NOW = os.environ["QA"], timezone.now()


def ago(minutes):
    return NOW - timedelta(minutes=minutes)


project, _ = Project.objects.get_or_create(slug="qa-checks", defaults={"name": "QA checks", "repo_path": f"{Q}/repo", "jira_key": "CHK"})
for rows in (Landing, Run, MachineAnswer):
    rows.objects.filter(project=project).delete()
TITLES = {1: "Only the merge can turn it green", 2: "Another red check beside it", 3: "GitHub's list is short", 4: "A check that never started",
          5: "GitHub can't tell yet"}
for n, title in TITLES.items():
    key = f"CHK-{n}"
    JiraIssue.objects.update_or_create(project=project, key=key, defaults={"summary": title, "status": "In Review", "type": "Task"})
    row, _ = Instance.objects.update_or_create(project=project, worktree_path=f"{Q}/worktree-{key}", defaults={
        "kind": "issue", "branch": f"feature/{key}", "issue_key": key, "state": "no_stack", "checked_at": NOW})
    review = Run.objects.create(project=project, kind="reviewer", instance=row, issue_key=key, requested_by="ada", checkout_path=row.worktree_path,
                                status="done", outcome="approved", marker="APPROVED — ready to merge", started=ago(50), finished=ago(40), exit_code=0)
    Run.objects.filter(pk=review.pk).update(created=ago(50))
    if n == 4:
        way = "close the pull request on GitHub and open it again (this starts the check, and the approval stays on the commit), then Merge again"
        steps = [("merge", "qa/app#11 merged (0123456789ab)", True), ("land", "the lander's commit 4aaaaaaaaaaa", True),
                 ("ci", "qa/parent#4: waiting on its CI on 4aaaaaaaaaaa, up to 30 min", True),
                 ("ci", f"qa/parent#4: contracts.yml not started on 4aaaaaaaaaaa after 5 min: {way} if this landing has stopped meanwhile", True),
                 ("merge", f"qa/parent#4: contracts.yml still not started on 4aaaaaaaaaaa after 30 min: {way}", False)]
        landing = Landing.objects.create(project=project, instance=row, issue_key=key, worktree_path=row.worktree_path, requested_by="ada",
                                         status="failed", started=ago(35), finished=ago(4), merged=["https://github.com/qa/app/pull/11"],
                                         steps=[{"step": s, "ok": ok, "detail": d, "at": ago(30).isoformat()} for s, d, ok in steps],
                                         error=f"partly merged: qa/app#11 merged; still open: qa/parent#4. It stopped on: {steps[-1][1]}")
        Landing.objects.filter(pk=landing.pk).update(created=ago(36))
print("qa-checks ready:", ", ".join(f"CHK-{n}" for n in TITLES))
