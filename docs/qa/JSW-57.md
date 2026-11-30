# QA plan: JSW-57 — Issue view: a horizontal stage timeline under the title (done, now, still to come)

What a browser shows of this issue is the **stage strip** on an issue's page (`/issues/<KEY>`): under the title and
subtitle, above the tabs, on every tab. The stages are derived on the server (`core/issue_stages.py`); every path the
browser can't set up cheaply (a conflict, QA runs, a station, a merge outside the app, Done) is in the Coverage table's
tests.

## Instance

- N: 191 (`instance.sh lookup --checkout <worktree>` in the worktree)
- URLs: frontend http://i191.localhost:23572 · api http://i191.localhost:23570 (the names `./stack status --instance 191` prints: `web app`, `API docs`)
- Start: `./stack start --instance 191` from the worktree root.
- Login: the instance's UI-check staff user, `JSW_UI_CHECK_USER` / `JSW_UI_CHECK_PASSWORD` (set in the main checkout's
  `jira-sdlc-web/backend/.env.local`; the stack creates the user at every start). Sign in at
  http://i191.localhost:23572/login; take no screenshot while the password field is filled.

## Setup

From the worktree root. The first line loads the instance's own environment (its database): never print it. The script
writes the instance's own database only: two Jira read-model issues and their runs, approvals, a landing and an
instance row (no worktree, no git, no Jira, no GitHub).

```bash
set -a; . ~/.local/state/jsw/i191/env; set +a
cd jira-sdlc-web/backend/server
cat > /tmp/jsw57-setup.py <<'PY'
import os
from datetime import timedelta
from django.db import transaction
from django.utils import timezone
from core.events import emit
from core.models import Instance, JiraIssue, Landing, Project, Resolution, Run

T = os.environ["QA_T"]
now = timezone.now()
at = lambda m: now - timedelta(minutes=120 - m)

def run(project, kind, key, m, **over):
    status = over.pop("status", "done")
    r = Run.objects.create(project=project, kind=kind, issue_key="" if kind == "assigner" else key,
                           issue_keys=[key] if kind == "assigner" else [], status=status, **over)
    Run.objects.filter(pk=r.pk).update(created=at(m), finished=at(m + 1) if status == "done" else None)
    return r

def approve(project, key, m):
    with transaction.atomic():
        e = emit("issue.approved", project, {"key": key, "by": "ui-check", "at": at(m).isoformat()})
    e.created = at(m); e.save(update_fields=["created"])

# A: a workspace issue (members) whose member PR is merged and whose landing PR waits for its merge.
ws = Project.objects.get(slug="jira-sdlc-web")
a = f"JSW-9{T[-3:]}1"
JiraIssue.objects.filter(key=a).delete()
JiraIssue.objects.create(project=ws, key=a, summary=f"QA {T}: a landing PR waiting", status="In Review")
run(ws, "assigner", a, 0, requested_by="ui-check")
approve(ws, a, 2)
member = "https://github.com/sdlctools/jira-sdlc-web/pull/314"
mpr = [{"url": member, "slug": "sdlctools/jira-sdlc-web", "number": 314}]
run(ws, "executor", a, 10, requested_by="ui-check", pr_url=member, prs=mpr, qa={"state": "none", "reason": "backend only"})
run(ws, "reviewer", a, 20, requested_by="ui-check", outcome="changes_requested", marker="CHANGES REQUESTED — a test is missing")
run(ws, "executor", a, 30, requested_by="ui-check", pr_url=member, prs=mpr, qa={"state": "none", "reason": "backend only"})
run(ws, "reviewer", a, 40, requested_by="ui-check", outcome="approved", marker="APPROVED — the test is in",
    report="## Verdict\n\nAPPROVED — the test is in", prs=mpr)
landing = Landing.objects.create(project=ws, issue_key=a, worktree_path=f"/tmp/qa-{T}-a", branch=f"feature/{a}-qa",
    status="failed", requested_by="ui-check", merged=[member], error="the landing PR isn't mergeable yet",
    steps=[{"step": "merge", "ok": True, "detail": "sdlctools/jira-sdlc-web#314 merged into development", "at": at(51).isoformat()}])
Landing.objects.filter(pk=landing.pk).update(created=at(50), finished=at(53))
lpr = "https://github.com/sdlctools/jira-sdlc/pull/50"
review = run(ws, "reviewer", a, 52, requested_by=f"landing {landing.pk}", outcome="approved", marker="APPROVED — the landing PR",
             pr_url=lpr, prs=[{"url": lpr, "slug": "sdlctools/jira-sdlc", "number": 50}])
Landing.objects.filter(pk=landing.pk).update(review_run=review)
Instance.objects.create(project=ws, kind="issue", worktree_path=f"/tmp/qa-{T}-a", branch=f"feature/{a}-qa", issue_key=a,
                        n=None, state="no_stack", checked_at=now, gate_phase="review-landing", gate_read_at=at(55))

# B: a single-repo issue whose reviewer asked for changes.
ced = Project.objects.get(slug="cedit")
b = f"CED-9{T[-3:]}2"
JiraIssue.objects.filter(key=b).delete()
JiraIssue.objects.create(project=ced, key=b, summary=f"QA {T}: changes requested", status="In Progress")
run(ced, "assigner", b, 0, requested_by="ui-check")
approve(ced, b, 2)
run(ced, "executor", b, 10, requested_by="ui-check", pr_url="https://github.com/o/cedit/pull/7")
run(ced, "reviewer", b, 20, requested_by="ui-check", outcome="changes_requested",
    marker="CHANGES REQUESTED — the empty state is missing")

# C (after the review, run 239): a workspace issue whose merge conflict was resolved, then merged by the app's landing.
c = f"JSW-9{T[-3:]}3"
JiraIssue.objects.filter(key=c).delete()
JiraIssue.objects.create(project=ws, key=c, summary=f"QA {T}: resolved, then landed", status="In Review")
run(ws, "assigner", c, 0, requested_by="ui-check")
approve(ws, c, 2)
cpr = "https://github.com/sdlctools/jira-sdlc-web/pull/315"
run(ws, "executor", c, 10, requested_by="ui-check", pr_url=cpr, prs=[{"url": cpr, "slug": "sdlctools/jira-sdlc-web", "number": 315}],
    qa={"state": "none", "reason": "backend only"})
run(ws, "reviewer", c, 20, requested_by="ui-check", outcome="approved", marker="APPROVED — ready")
ci = Instance.objects.create(project=ws, kind="issue", worktree_path=f"/tmp/qa-{T}-c", branch=f"feature/{c}-qa", issue_key=c,
                             n=None, state="no_stack", checked_at=now, gate_phase="merged", gate_read_at=at(36))
res = Resolution.objects.create(project=ws, instance=ci, issue_key=c, worktree_path=f"/tmp/qa-{T}-c", status="approved",
                                by="hand", started_by="ui-check", finished=at(28))
Resolution.objects.filter(pk=res.pk).update(created=at(25))
clpr = "https://github.com/sdlctools/jira-sdlc/pull/51"
cland = Landing.objects.create(project=ws, issue_key=c, worktree_path=f"/tmp/qa-{T}-c", branch=f"feature/{c}-qa",
    status="done", requested_by="ui-check", merged=[cpr, clpr],
    steps=[{"step": "merge", "ok": True, "detail": "sdlctools/jira-sdlc-web#315 merged into development", "at": at(31).isoformat()},
           {"step": "merge", "ok": True, "detail": "sdlctools/jira-sdlc#51 merged into development", "at": at(34).isoformat()}])
Landing.objects.filter(pk=cland.pk).update(created=at(30), finished=at(35))
creview = run(ws, "reviewer", c, 32, requested_by=f"landing {cland.pk}", outcome="approved", marker="APPROVED — the landing PR",
              pr_url=clpr, prs=[{"url": clpr, "slug": "sdlctools/jira-sdlc", "number": 51}])
Landing.objects.filter(pk=cland.pk).update(review_run=creview)

# D (after the review, run 239): a single-repo issue merged outside the app, with no reviewer run the app recorded.
d = f"CED-9{T[-3:]}4"
JiraIssue.objects.filter(key=d).delete()
JiraIssue.objects.create(project=ced, key=d, summary=f"QA {T}: merged by hand", status="In Review")
run(ced, "assigner", d, 0, requested_by="ui-check")
approve(ced, d, 2)
run(ced, "executor", d, 10, requested_by="ui-check", pr_url="https://github.com/o/cedit/pull/8")
Instance.objects.create(project=ced, kind="issue", worktree_path=f"/tmp/qa-{T}-d", branch=f"feature/{d}-qa", issue_key=d,
                        n=None, state="no_stack", checked_at=now, gate_phase="merged", gate_read_at=at(20),
                        merged_outside_at=at(20))

# E (after the re-review, run 246): a single-repo issue whose review asked for changes, revised, then merged outside the
# app with no new review.
e = f"CED-9{T[-3:]}5"
JiraIssue.objects.filter(key=e).delete()
JiraIssue.objects.create(project=ced, key=e, summary=f"QA {T}: revised, then merged", status="In Review")
run(ced, "assigner", e, 0, requested_by="ui-check")
approve(ced, e, 2)
run(ced, "executor", e, 10, requested_by="ui-check", pr_url="https://github.com/o/cedit/pull/9")
run(ced, "reviewer", e, 20, requested_by="ui-check", outcome="changes_requested", marker="CHANGES REQUESTED — a test")
run(ced, "executor", e, 30, requested_by="ui-check", pr_url="https://github.com/o/cedit/pull/9")
Instance.objects.create(project=ced, kind="issue", worktree_path=f"/tmp/qa-{T}-e", branch=f"feature/{e}-qa", issue_key=e,
                        n=None, state="no_stack", checked_at=now, gate_phase="merged", gate_read_at=at(40),
                        merged_outside_at=at(40))
print(f"A={a} B={b} C={c} D={d} E={e} LANDING={landing.pk}")
PY
QA_T=$(date +%H%M%S) "$PWD/../../venv/bin/python" manage.py shell < /tmp/jsw57-setup.py 2>/dev/null | tail -1
```

1. It prints `A=JSW-9<nnn>1 B=CED-9<nnn>2 C=JSW-9<nnn>3 D=CED-9<nnn>4 E=CED-9<nnn>5 LANDING=<n>`. Keep them: the
   steps write `<A>`, `<B>`, `<C>`, `<D>`, `<E>` and `<LANDING>`. `<A>` is a workspace issue (with members): planned, approved, built twice,
   reviewed twice (changes asked, then approved), its member PR #314 merged by landing `<LANDING>`, which then failed;
   its landing PR #50 approved and not merged. `<B>` is a single-repo issue whose reviewer asked for changes. `<C>` is a
   workspace issue reviewed, paused by a merge conflict resolved by hand, then landed by the app (#315 and #51 merged).
   `<D>` is a single-repo issue whose PR #8 was merged outside the app, with no reviewer run recorded. `<E>` is a single-repo issue
   whose reviewer asked for changes, revised by a second executor run, then merged outside the app with no new review.
2. Sign in as the Login above. The header shows the user's name, `ui-check`.

## Steps

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | open http://i191.localhost:23572/issues/`<A>` | under the heading `<A>` and its subtitle "QA <digits>: a landing PR waiting", and above the tabs ("Overview", "Description", …), a row of nine stages, in this order: "Planned", "Approved", "Executor", "QA", "Reviewer", "Member PRs merged", "Landing reviewer", "Landing PR merged", "Done" | screenshot, console | `jira-sdlc-web/frontend/src/views/issues/IssueMain.tsx`, `jira-sdlc-web/frontend/src/views/issues/IssueStages.tsx`, `jira-sdlc-web/backend/server/core/issue_stages.py` |
| 2 | read the first five stages | "Planned", "Approved": each "Done", a date and time, "ui-check". "Executor": "Done", "ui-check · 2 runs · #314" (#314 a link). "QA": "Skipped", "The executor said QA: none", then "backend only". "Reviewer": "Done", "ui-check · 2 runs". Green check dots on all but QA, whose dot is a dashed circle with a dash | screenshot | `jira-sdlc-web/frontend/src/views/issues/IssueStages.tsx`, `jira-sdlc-web/frontend/src/design-system/components/navigation/StageStepper/StageStepper.tsx`, `jira-sdlc-web/backend/server/core/issue_stages.py` |
| 3 | read the last four stages | "Member PRs merged": "Done", "ui-check · #314". "Landing reviewer": "Done", "the app (landing `<LANDING>`)". "Landing PR merged": a red dot with a ring around it, "Failed", "the landing PR isn't mergeable yet", and a filled button "Merge #50". "Done": "Still to come", an empty grey circle, no button. The line between the dots is green up to "Landing PR merged" and grey after it | screenshot | `jira-sdlc-web/frontend/src/views/issues/IssueStages.tsx`, `jira-sdlc-web/frontend/src/views/issues/stageText.ts`, `jira-sdlc-web/backend/server/core/issue_stages.py` |
| 4 | click "Merge #50" | the address is http://i191.localhost:23572/issues/`<A>`/landing; the "Landing" tab is selected; the same nine stages are still shown above the tabs | screenshot | `jira-sdlc-web/frontend/src/views/issues/IssueStages.tsx`, `jira-sdlc-web/frontend/src/views/issues/IssueMain.tsx` |
| 5 | click the word "Reviewer" in the strip (the stage's name, not the tab) | a dialog titled "Reviewer" opens, the page behind it unchanged: "Run <n>"; "Outcome" a badge "Finished"; "Its last line" "APPROVED — the test is in"; "Cost" "unmeasured"; "Pull requests" a link "sdlctools/jira-sdlc-web/pull/314"; "Report" with a heading "Verdict"; at the bottom "The Reviewer tab: its full transcript" and "Close" | screenshot, console, network | `jira-sdlc-web/frontend/src/views/issues/IssueStages.tsx`, `jira-sdlc-web/frontend/src/api/setup.ts` |
| 6 | click "Close", then click "Member PRs merged" in the strip | the first dialog closes; a dialog titled "Member PRs merged" opens with the heading "Landing `<LANDING>`", "Landing failed", "The landing stopped", "the landing PR isn't mergeable yet", "Merged: sdlctools/jira-sdlc-web/pull/314" and "merge: sdlctools/jira-sdlc-web#314 merged into development"; at the bottom "The Landing tab: its full transcript" and "Close" | screenshot | `jira-sdlc-web/frontend/src/views/issues/IssueStages.tsx`, `jira-sdlc-web/frontend/src/views/projects/MergePanel.tsx` |
| 7 | click "The Landing tab: its full transcript" | the dialog closes; the address ends `/issues/<A>/landing` | screenshot | `jira-sdlc-web/frontend/src/views/issues/IssueStages.tsx` |
| 8 | open http://i191.localhost:23572/issues/`<B>`/reviewer | seven stages: "Planned", "Approved", "Executor", "QA", "Reviewer", "PR merged", "Done" (no "Member PRs merged", "Landing reviewer" or "Landing PR merged"). "Executor": an orange dot with a ring, "Needs you", "#7", "CHANGES REQUESTED — the empty state is missing", a button "Review the changes requested". "QA": "Skipped", "QA is off". "Reviewer", "PR merged", "Done": "Still to come" | screenshot | `jira-sdlc-web/frontend/src/views/issues/IssueStages.tsx`, `jira-sdlc-web/backend/server/core/issue_stages.py` |
| 9 | click "Review the changes requested" | the address ends `/issues/<B>/executor`; the "Executor" tab is selected | screenshot | `jira-sdlc-web/frontend/src/views/issues/IssueStages.tsx` |
| 10 | open http://i191.localhost:23572/he/issues/`<B>` | the page is right to left; the strip is named "השלבים של המשימה"; its first stage, "תוכננה" ("הושלם"), is the rightmost and the line runs from right to left; "מבצע" reads "ממתין לך" with a button "לעבור על השינויים שהתבקשו"; "בדיקות QA" reads "דולג", "QA כבוי"; the last stage, "הושלמה", is the leftmost | screenshot | `jira-sdlc-web/frontend/src/locales/he.ts`, `jira-sdlc-web/frontend/src/design-system/components/navigation/StageStepper/StageStepper.tsx` |
| 11 | resize the window to 600 px wide and open http://i191.localhost:23572/issues/`<A>` | the nine stages wrap onto three or more rows; nothing is cut off and the page has no sideways scroll bar | screenshot | `jira-sdlc-web/frontend/src/design-system/components/navigation/StageStepper/StageStepper.tsx` |
| 12 | open http://i191.localhost:23572/dev/design/navigation/StageStepper (the design gallery: Base → Navigation → StageStepper) | the breadcrumb reads "Base / Navigation / StageStepper"; five demos: "Under way: done, now running, still to come", "The reader's turn: an action on the current stage", "Failed, and unknown", "Stages that open a summary", "Many stages wrap on a narrow frame"; in the fourth, clicking "Fetch" shows "Opened: Fetch" under it | screenshot | `jira-sdlc-web/frontend/src/design-system/components/navigation/StageStepper/StageStepper.gallery.tsx` |
| 13 | resize the window back to its full width and open http://i191.localhost:23572/issues/`<C>` | the page loads (no error message in place of the issue): ten stages, in this order: "Planned", "Approved", "Executor", "QA", "Reviewer", "Merge conflict", "Member PRs merged", "Landing reviewer", "Landing PR merged", "Done". "Merge conflict": "Done". "Member PRs merged": "Done", "#315". "Landing PR merged": "Done", "#51". "Done": "Needs you" and a button "Move it to Done in Jira" | screenshot, console, network | `jira-sdlc-web/backend/server/core/issue_stages.py`, `jira-sdlc-web/frontend/src/views/issues/IssueStages.tsx` |
| 14 | open http://i191.localhost:23572/issues/`<D>` | seven stages. "Executor": "Done", "#8". "QA": "Skipped", "QA is off". "Reviewer": "Not recorded", "The app has no record of it", and no "Start the reviewer" button anywhere in the strip. "PR merged": "Done", "Merged outside the app". "Done": "Needs you" and a button "Move it to Done in Jira" | screenshot | `jira-sdlc-web/backend/server/core/issue_stages.py`, `jira-sdlc-web/frontend/src/views/issues/stageText.ts` |
| 15 | open http://i191.localhost:23572/issues/`<E>`, then click the word "Reviewer" in the strip | seven stages. "Executor": "Done", "ui-check · 2 runs · #9". "QA": "Skipped". "Reviewer": "Done", "ui-check". "PR merged": "Done", "Merged outside the app". "Done": "Needs you" and a button "Move it to Done in Jira", the only button in the strip (no "Review the changes requested", no "Start the reviewer"). The dialog titled "Reviewer" shows "Its last line" "CHANGES REQUESTED — a test" | screenshot | `jira-sdlc-web/backend/server/core/issue_stages.py`, `jira-sdlc-web/frontend/src/views/issues/IssueStages.tsx` |

## Coverage

The backend tests are `jira-sdlc-web/backend/server/core/tests/test_issue_stages.py`; the frontend tests are in
`jira-sdlc-web/frontend/src/`: `views/issues/stages.test.tsx`, `views/issues/stageText.test.ts`, `views/issues/issue.test.tsx`
and `design-system/components/navigation/StageStepper/StageStepper.test.tsx`.

| Done when | Steps |
| -- | -- |
| A horizontal stage strip under the ScreenHeader and above PanelTabs in IssueMain.tsx, on every tab. It wraps or scrolls on a narrow window, mirrors in RTL (logical properties, direction-bearing icons flipped), and every string is in both en.ts and he.ts. | 1, 4, 9, 10, 11; both catalogs: `locales.test.ts` (same keys, none untranslated); the order on the page: `issue.test.tsx` "shows its stages under the title and above the tabs, on every tab" |
| The stages, in order: planned, approved, executor, QA, reviewer, member PRs merged, landing reviewer, landing PR merged, Done. Each is done, now or still to come. A resolution is shown as its own stage at the point where it paused the flow, as long as it is open, and as done after. | 1, 8, 13 (a resolved conflict, then the app's landing); the open resolution: none: covered by `test_issue_stages.py` `test_a_conflict_is_its_own_stage_where_it_paused_the_flow_then_done` |
| Done stages show when, by whom (the recorded actor, as the Timeline tab names it) and a link to their run, PR or landing. | 2, 3, 5, 6 |
| The now stage says what is happening or what the user must do, in words that name the thing; where an action exists in the app, the stage links to it. | 3, 4, 8, 9; "answer card 53", a running run, "approve the issue", "resolve the merge conflict": none: covered by `stageText.test.ts` "names the user's next step…", `stages.test.tsx` "names the card a running stage waits on…", `test_issue_stages.py` `test_a_running_executor_is_now_and_names_its_card`, `test_a_planned_issue_waits_for_its_approval` |
| Skipped stages say so, with the reason: QA none (the executor's QA: none, the QA setting off, no browser on this station); no members: one 'PR merged' stage. | 2 (QA: none), 8 (QA off, PR merged); no browser: none: covered by `test_issue_stages.py` `test_qa_with_no_browser_on_this_station_is_skipped`, `stageText.test.ts` |
| Repeated runs don't add stages: the stage shows its latest run and how many there were. | 2 ("2 runs"); the resume after a limit: none: covered by `test_issue_stages.py` `test_a_limit_stop_is_resumed_and_a_failure_started_again` |
| Clicking a done stage opens that run's summary without leaving the page: outcome, its report, its PRs, its cost, and a link to the role's tab; also the landing's steps for the landing stages. | 5, 6, 7; a station's run: none: covered by `test_issue_stages.py` `test_a_stations_waiting_run_says_answer_there` (the stage) |
| The strip updates with the page: part of the same issue-work read and refreshes on the issue's events. | none: covered by `issue.test.tsx` "moves its stages on the issue's events, as the rest of the view" and `test_issue_stages.py` `test_the_stages_are_part_of_the_issue_work_read` |
| Tests: backend unit tests for each path; frontend tests for the strip's states, the now stage's action text, the skipped reasons and the summary opening; the new component's gallery demos. `pytest -q`, `yarn test:run`, `yarn lint`, `yarn build` pass. | 12 (the gallery); the rest none: the commands, in the executor's run report |
| Derived, not a new lifecycle: no new model, no migration, no stored stage; where the flow is comes from `repos.sh gate`'s phase as last read; unmeasured is not zero, nothing is guessed. | 14 (a reviewer the app never ran on merged work: not recorded), 15 (a review that asked for changes, then a revision, merged: done, nothing asked); the rest none: the reviewer's reading of `core/issue_stages.py`; `test_issue_stages.py` `test_a_gate_read_before_the_latest_executor_run_is_about_earlier_work`, `test_done_in_jira_leaves_what_the_app_never_recorded_unknown`, `test_merged_outside_the_app_is_done_by_nobody_recorded` |
| A horizontal stepper as a base component (its folder, tests, gallery demos and doc), domain-free, the domain stages mapped in views/issues/. | 12; the rest none: `conventions.test.ts` (folder, tests, gallery, doc heading), `StageStepper.test.tsx` |
