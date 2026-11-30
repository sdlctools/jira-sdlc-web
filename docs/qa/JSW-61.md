# QA plan: JSW-61 — Teams, phase 1: teams on a station, a default team, one team per request, runs take their role's profile from it

What a browser shows of this issue: **Settings → Teams** (the teams, the default, the built-in default), the profile
retire gate on **Settings → Worker profiles**, **Settings → QA** without its profile picker, **Setup → Workers**' one
line, the Backlog tab's **Plan it** dialog, a planned request's **team and its change**, and the team on the **issue
view** and its runs. Resolution, the migration and the API are covered by the backend tests named in Coverage. An
instance never plans (it refuses the assigner, JSW-29), so Plan it's dialog is checked up to its submit, not past it.

## Instance

- N: 230 (`instance.sh lookup --checkout <worktree>` in the worktree)
- URLs: frontend http://i230.localhost:23689 · api http://i230.localhost:23687 (the names `./stack status --instance 230` prints: `web app`, `API docs`)
- Start: `./stack start --instance 230` from the worktree root (it applies the migration `0043_teams`).
- Login: the instance's UI-check staff user, `JSW_UI_CHECK_USER` / `JSW_UI_CHECK_PASSWORD` (set in the main checkout's
  `jira-sdlc-web/backend/.env.local`; the stack creates the user at every start). Sign in at
  http://i230.localhost:23689/login; take no screenshot while the password field is filled.

## Setup

From the worktree root. The first line loads the instance's own environment (its database): never print it. The script
writes the instance's own database only: two teams, no default team, a backlog item in a draft request, a planned
request with one Jira read-model issue, and an executor run of that issue (no worktree, no git, no Jira, no GitHub). It
is safe to run again.

```bash
set -a; . ~/.local/state/jsw/i230/env; set +a
cd jira-sdlc-web/backend/server
cat > /tmp/jsw61-setup.py <<'PY'
from django.db import transaction
from django.utils import timezone
from core import backlog
from core.events import emit
from core.models import BacklogItem, BacklogRequest, JiraIssue, Project, Run, Team, WorkerProfile

p = Project.objects.get(slug="jira-sdlc-web")
opus, sonnet, fable = (WorkerProfile.objects.get(name=n) for n in ("opus-high", "sonnet-high", "fable-high"))
for n in ("opus-high", "sonnet-high", "fable-high"):
    WorkerProfile.objects.filter(name=n).update(retired=False)
with transaction.atomic():
    Team.objects.update(is_default=False)
    alpha, _ = Team.objects.update_or_create(name="qa-alpha", defaults={"executor": opus, "reviewer": sonnet,
                                                                      "assigner": None, "qa": None})
    beta, _ = Team.objects.update_or_create(name="qa-beta", defaults={"executor": fable, "reviewer": None,
                                                                    "assigner": None, "qa": None})
draft = BacklogRequest.objects.filter(project=p, title="QA-61 draft", status="draft").first()
if draft is None:
    item = backlog.add(p, {"title": "QA-61 item"}, by="qa-setup")
    backlog.triage(item, by="qa-setup")
    draft = backlog.make_request(p, [item.pk], title="QA-61 draft", by="qa-setup")
JiraIssue.objects.update_or_create(project=p, key="JSW-9061", defaults={"summary": "QA-61 issue", "status": "In Progress"})
planned = BacklogRequest.objects.filter(project=p, title="QA-61 planned").first()
with transaction.atomic():
    if planned is None:
        planned = BacklogRequest.objects.create(project=p, title="QA-61 planned", by="qa-setup", status="planned",
                                                issue_keys=["JSW-9061"], team=alpha)
    else:
        BacklogRequest.objects.filter(pk=planned.pk).update(team=alpha, status="planned", issue_keys=["JSW-9061"])
    if not Run.objects.filter(project=p, issue_key="JSW-9061", kind="executor").exists():
        run = Run.objects.create(project=p, kind="executor", issue_key="JSW-9061", status="done", requested_by="qa-setup",
                                 profile=opus, model=opus.model, effort=opus.effort, team="qa-alpha",
                                 started=timezone.now(), finished=timezone.now())
        emit("run.queued", run, {"kind": "executor", "by": "qa-setup", "revises": None, "key": "JSW-9061",
                                 "profile": "opus-high", "team": "qa-alpha"})
print(f"draft={draft.pk} planned={planned.pk}")
PY
"$PWD/../../venv/bin/python" manage.py shell < /tmp/jsw61-setup.py
```

It prints `draft=<D> planned=<P>`: the two request ids the steps below use.

## Steps

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | open http://i230.localhost:23689/settings/teams | a tab "Teams" is selected; a warning titled "No default team" shows; teams named "qa-alpha" and "qa-beta" are listed, neither table with "Default" under its name | screenshot | `jira-sdlc-web/frontend/src/views/settings/TeamsTab.tsx`, `jira-sdlc-web/backend/server/core/teams.py` |
| 2 | look at the section "The built-in default" on the same page | it lists Assigner opus high, Executor opus high, Reviewer sonnet high, QA sonnet, read-only (no picker) | screenshot | `jira-sdlc-web/frontend/src/views/settings/TeamsTab.tsx` |
| 3 | on the "qa-alpha" card, look at its round table | the table reads "qa-alpha"; four seats around it: Executor with an avatar "Op" (a blue ring) and "opus-high" under it, Reviewer with "So" (an orange ring) and "sonnet-high", Assigner and QA empty (a dashed ring) with "built-in default" under them | screenshot | `jira-sdlc-web/frontend/src/views/settings/TeamsTab.tsx`, `jira-sdlc-web/frontend/src/design-system/components/charts/SeatTable/` |
| 4 | on the "qa-alpha" card, click "Make it the default" | the message "qa-alpha is this station's default team." shows; "qa-alpha"'s table carries "Default" under its name; the "No default team" warning is gone | screenshot, console | `jira-sdlc-web/frontend/src/views/settings/TeamsTab.tsx`, `jira-sdlc-web/backend/server/core/teams.py` |
| 5 | click "New team…", type `built-in` in "Name", click "Create the team" | under "Name": "built-in names the built-in default: pick another"; no team named "built-in" is listed | screenshot | `jira-sdlc-web/frontend/src/views/settings/TeamsTab.tsx`, `jira-sdlc-web/backend/server/core/teams.py` |
| 6 | open http://i230.localhost:23689/settings/profiles, click "Retire" on "opus-high" (confirm if asked) | a refusal naming the teams that hold it: it contains "profile opus-high is in team(s)" and "qa-alpha"; "opus-high" is not marked "Retired" | screenshot | `jira-sdlc-web/backend/server/core/profiles.py`, `jira-sdlc-web/frontend/src/views/settings/ProfilesTab.tsx` |
| 7 | open http://i230.localhost:23689/settings/qa | only the on/off switch for this station's QA is shown: no profile picker, and no "Sonnet" default line | screenshot | `jira-sdlc-web/frontend/src/views/settings/QaTab.tsx`, `jira-sdlc-web/backend/server/core/qa.py` |
| 8 | open http://i230.localhost:23689/projects/jira-sdlc-web/setup/workers | a section "Worker profiles" with one line naming "qa-alpha" as this station's default team, and a link "Manage the teams (Settings → Teams)"; no per-role pickers | screenshot | `jira-sdlc-web/frontend/src/views/projects/StationTeamLine.tsx`, `jira-sdlc-web/frontend/src/views/projects/SetupTab.tsx` |
| 9 | click "Manage the teams (Settings → Teams)" | the page http://i230.localhost:23689/settings/teams opens | screenshot | `jira-sdlc-web/frontend/src/views/projects/StationTeamLine.tsx` |
| 10 | open http://i230.localhost:23689/projects/jira-sdlc-web/backlog?request=<D> (Setup's `draft=`), click "Plan it" | a dialog "Plan the request" opens; this station's row ("… (this station)") is ticked; its team dropdown shows "qa-alpha"; any other station listed is disabled and says "needs N3" | screenshot | `jira-sdlc-web/frontend/src/views/projects/RequestTeamDialogs.tsx` |
| 11 | in the dialog, open the team dropdown | it offers "qa-alpha" and "qa-beta" (and the teams the migration made); close the dialog without planning | screenshot | `jira-sdlc-web/frontend/src/views/projects/RequestTeamDialogs.tsx` |
| 12 | open http://i230.localhost:23689/projects/jira-sdlc-web/backlog?request=<P> (Setup's `planned=`) | the request panel's "Team" reads "qa-alpha"; a "Change the team…" button shows | screenshot | `jira-sdlc-web/frontend/src/views/projects/BacklogRequestPanel.tsx`, `jira-sdlc-web/frontend/src/views/shared/RequestTeam.tsx` |
| 13 | click "Change the team…", pick "qa-beta", click "Change it" | the message "The request's team is now qa-beta." shows; "Team" reads "qa-beta"; under "Team changes" a line "qa-alpha → qa-beta, by <the signed-in user>, <a date>" | screenshot, console | `jira-sdlc-web/frontend/src/views/projects/RequestTeamDialogs.tsx`, `jira-sdlc-web/backend/server/core/teams.py` |
| 14 | open http://i230.localhost:23689/issues/JSW-9061 | the Overview shows a "Request" row linking "QA-61 planned" and a "Team" row reading "qa-beta" with its change "qa-alpha → qa-beta" | screenshot | `jira-sdlc-web/frontend/src/views/issues/IssueMain.tsx`, `jira-sdlc-web/backend/server/core/issue_work.py` |
| 15 | on the same issue, open its executor runs | the run shows its team "qa-alpha" (a "Team" chip, or "· team qa-alpha" in its line), as it was queued before the switch | screenshot | `jira-sdlc-web/frontend/src/views/shared/RunNumbers.tsx`, `jira-sdlc-web/frontend/src/views/shared/runNumbers.ts` |
| 16 | open http://i230.localhost:23689/settings/teams; on the "qa-beta" card press Tab until the seat "Reviewer" has the focus ring, press Enter, choose "sonnet-high · claude-sonnet-5-5, high" in the menu, then click "Save the roles" | the menu hung from the seat listed "Built-in (sonnet, high)" first and no retired profile; after the choice the Reviewer seat shows "So" and "sonnet-high"; after the save "qa-beta is saved." shows and the seat stays filled on reload | screenshot, console | `jira-sdlc-web/frontend/src/views/settings/TeamsTab.tsx`, `jira-sdlc-web/frontend/src/design-system/components/charts/SeatTable/` |
| 17 | open http://i230.localhost:23689/settings/teams in a window 1600 px wide, then 800 px wide; then the same in dark mode (the header's light/dark switch), and at http://i230.localhost:23689/he/settings/teams | at 1600 px the team cards sit two to a row ("qa-alpha" beside another team), each with its whole round table, its "Rename…" and "Make it the default" on the card's top row and its "Save the roles" under the table; the intro and the "No default team" warning (when shown) span both columns above them; at 800 px one card to a row; in Hebrew the first card of a row is on the right; the same in dark | screenshot, console | `jira-sdlc-web/frontend/src/views/settings/TeamsTab.tsx` |

## Coverage

| Done when | Steps |
| -- | -- |
| 1. Teams on a station (Settings → Teams, staff): a name and a profile per role; at most one default; the built-in default shown read-only; a retired profile can't be put in a team, retiring one a team uses is refused naming the teams; every write emits an event | 1, 2, 3, 4, 5, 6, 16, 17; the events and the refusals: `core/tests/test_teams.py` (`test_the_teams_api_lists_creates_edits_and_moves_the_default`, `test_teams_are_checked`), `test_profiles.py` (`…a_profile_a_team_holds_cant_be_retired`); the UI: `TeamsTab.test.tsx` |
| 2. A request's team, chosen once at Plan it: a dialog of the stations, a checkbox and a team dropdown preset to the default; only this station tickable, the others "needs N3"; stored on the request, shown on the request, its issues and every run | 10, 11, 12, 14, 15; storing it: `test_teams.py` `test_plan_stores_the_team_chosen_else_the_stations_default`; the dialog's body: `backlog.test.tsx` |
| 3. Changing a request's team any time after planning, for runs not yet queued; queued or running runs and revisions keep theirs; the switch recorded and shown | 13, 14, 15; `test_teams.py` `test_a_team_switch_applies_to_runs_not_yet_queued_and_is_recorded`, `test_a_run_records_its_team_and_the_picked_profile_and_the_revision_win` |
| 4. Resolution: revised run's → its own --profile → request's team → station's default → built-in; each run records its team, the payload and the station copy carry it | 15; none other in a browser: covered by `test_teams.py` (`test_resolution_…`, `test_a_stations_copied_run_keeps_its_team_by_name`), `test_profiles.py` (`test_resolution_the_runs_choice_then_its_team`), `test_qa.py` (`test_a_qa_run_gets_its_teams_qa_profile_else_sonnet`) |
| 5. Per-project role defaults and the station QA profile go; the migration makes one team per project, sets its requests, marks no default; landing and manager dropped | 1 (the instance's migrated teams are listed, none default), 7; `test_teams.py` `test_the_migration_turns_each_projects_role_defaults_into_a_team` |
| 6. Setup → Workers becomes one read-only line naming the station's default team (or the built-in) with a link to Settings → Teams | 8, 9; the built-in case: `setup.test.tsx` |
| 7. API and jsw: `jsw teams`, `request plan --team`, `request team`; the request's JSON carries its team | none: covered by the plugin's `jsw.test.sh` and the backend's `test_backlog.py` `test_the_commands_json_is_stable`, `test_teams.py` |
| 8. Docs: agent-operations rows, the Worker profile defaults row gone, the lead skill's planning step, architecture.md and stations.md | none: not a browser check (the docs in the diff) |
| 9. Tests: backend, frontend, the jsw verbs | none: the suites themselves (`pytest`, `yarn test:run`, `jsw.test.sh`) |
