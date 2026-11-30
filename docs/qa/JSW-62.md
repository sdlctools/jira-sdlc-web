# QA plan: JSW-62 — Jobs, slice 1: a project's job (a skill, a manager, its agents as runs), its plan card, its report, its page with the conversation grid

## Instance

- N: the worktree's (`instance.sh lookup` in the worktree; 131 when this plan was written)
- URLs: frontend `http://i<N>.localhost:<frontend port>` · api `http://i<N>.localhost:<api port>` (`./stack status --instance <N>` prints both)
- Start: `./stack start --instance <N>` from the workspace root
- Login: the instance's UI-check staff user (`JSW_UI_CHECK_USER` in the main checkout's `jira-sdlc-web/backend/.env.local`; its password is `JSW_UI_CHECK_PASSWORD` there, never shown)

## Setup

1. From the worktree root, make a scratch project and a job whose plan waits for the user, in the instance's own
   database (no run is queued and nothing is spent):

   ```bash
   N=$(bash jira-sdlc-plugin/plugins/jira-sdlc/skills/_shared/scripts/posix/instance.sh lookup --checkout "$PWD" | sed -n 's/^instance=//p')
   R="$HOME/.local/state/jsw/i$N/qa-jobs/repo"; mkdir -p "$R" && git -C "$R" init -q -b main \
     && git -C "$R" -c user.name=qa -c user.email=qa@localhost commit -q --allow-empty -m first
   ( set -a; . "$HOME/.local/state/jsw/i$N/env"; set +a; cd jira-sdlc-web/backend/server \
     && ../../venv/bin/python manage.py shell -c "
   from core.models import Job, Project
   p, _ = Project.objects.get_or_create(slug='qa-jobs', defaults={'name': 'QA jobs', 'repo_path': '$R'})
   plan = [{'id': 'backend', 'title': 'Backend', 'size': 1200, 'brief': 'Review **core/**: the step mover.', 'role': 'reviewer'},
           {'id': 'frontend', 'title': 'Frontend', 'size': 800, 'brief': 'Review frontend/src/views/jobs.', 'role': 'reviewer'},
           {'id': 'plugin', 'title': 'Plugin', 'size': 300, 'brief': 'Review the jsw job verbs.', 'role': 'reviewer'}]
   for title in ('QA job: run', 'QA job: revise'):
       j = Job.objects.create(project=p, title=title, skill='qa-none', drive='fresh', by='qa', state='plan_ready', plan_proposed=plan)
       print(title, j.pk)" )
   ```

   It prints `QA job: run <A>` and `QA job: revise <B>`: the two job ids the steps use.

## Steps

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | sign in, then open `<frontend>/projects/qa-jobs/jobs` | a tab "Jobs" selected; a table with the rows "QA job: run" and "QA job: revise", each in state "Plan waits for you"; a button "New job…" | screenshot | `jira-sdlc-web/frontend/src/views/jobs/JobsTab.tsx`, `jira-sdlc-web/frontend/src/views/projects/ProjectMain.tsx` |
| 2 | open `<frontend>/waiting` | a section "Plans waiting for you" listing "QA job: run" and "QA job: revise", each with "Plan waits for you" and "QA jobs"; no line "Nothing is waiting on you."; the sidebar's "Waiting on you" shows a number of at least 2 (the plans count with the ideas' open questions) | screenshot | `jira-sdlc-web/frontend/src/views/ideas/WaitingMain.tsx`, `jira-sdlc-web/frontend/src/views/main/navCounts.ts`, `jira-sdlc-web/backend/server/core/job_views.py` |
| 3 | click "QA job: run" | the page `/projects/qa-jobs/jobs/<A>`, heading "QA job: run", the line `/qa-none`, a badge "Plan waits for you", a card "The plan waits for you" with three nodes "Backend" (`1200`), "Frontend" (`800`), "Plugin" (`300`), and the text "3 node(s) will run" | screenshot | `jira-sdlc-web/frontend/src/views/jobs/JobMain.tsx`, `jira-sdlc-web/frontend/src/views/jobs/PlanCard.tsx` |
| 4 | click "Brief" on the Backend node | under it: "Review core/: the step mover." with "core/" in bold; the button now reads "Hide the brief" | screenshot | `jira-sdlc-web/frontend/src/views/jobs/PlanCard.tsx` |
| 5 | tick "Frontend" and "Plugin", then click "Merge the selected (2)" | two nodes: "Backend" and "Frontend + Plugin" (size `1100`, the line "from frontend, plugin"); "2 node(s) will run" | screenshot | `jira-sdlc-web/frontend/src/lib/jobs/plan.ts` |
| 6 | click "Add a node…", type Title "Docs", Brief "Read docs/.", leave Seat "Reviewer", click "Add it" | a third node "Docs" with the chip "added"; "3 node(s) will run" | screenshot | `jira-sdlc-web/frontend/src/views/jobs/PlanCard.tsx` |
| 7 | click "Drop" on the Backend node | the nodes are "Frontend + Plugin" and "Docs"; "2 node(s) will run" | screenshot | `jira-sdlc-web/frontend/src/views/jobs/PlanCard.tsx` |
| 8 | click "Undo the last edit" | "Backend" is back; "3 node(s) will run"; then click "Drop" on Backend again | screenshot | `jira-sdlc-web/frontend/src/views/jobs/PlanCard.tsx` |
| 9 | click "Run" | a message "The plan runs: its manager starts the agents."; the badge reads "Running"; "The plan as it ran" lists "Frontend + Plugin" and "Docs"; "Your edits" lists "Merged frontend, plugin into frontend", "Added a1", "Dropped backend" (each "· ui-check"); under "Conversations" a tile "Start step" with the chip "Manager" | screenshot, network | `jira-sdlc-web/frontend/src/views/jobs/JobMain.tsx`, `jira-sdlc-web/backend/server/core/jobs.py` |
| 10 | click "Cancel the job", then "Cancel the job" in the dialog | a message "Job <A> cancelled."; the badge reads "Cancelled"; the "Start step" tile reads "Cancelled" | screenshot | `jira-sdlc-web/frontend/src/views/jobs/JobMain.tsx`, `jira-sdlc-web/backend/server/core/jobs.py` |
| 11 | open `<frontend>/projects/qa-jobs/jobs/<B>`, type "Three reviewers: backend, frontend, plugin." in "A note for the manager", click "Revise with a note" | a message "Sent back to the manager with your note."; the badge reads "Planning"; "Your notes to the manager" lists "Three reviewers: backend, frontend, plugin. · ui-check"; a tile "Plan step" appears; then cancel the job as in step 10 | screenshot | `jira-sdlc-web/frontend/src/views/jobs/JobMain.tsx`, `jira-sdlc-web/backend/server/core/jobs.py` |
| 12 | open `<frontend>/settings/teams` | each team's table has five seats: Assigner, Executor, Reviewer, QA, Manager; the built-in default lists "Manager" with `opus, high` | screenshot | `jira-sdlc-web/frontend/src/views/settings/TeamsTab.tsx`, `jira-sdlc-web/backend/server/core/teams.py` |
| 13 | switch the language to Hebrew on `<frontend>/he/projects/qa-jobs/jobs/<A>` | the page reads right to left; the heading "QA job: run" as written; the badge "בוטלה" | screenshot | `jira-sdlc-web/frontend/src/locales/he.ts` |

## Coverage

| Done when | Steps |
| -- | -- |
| 1. Job (web): a project's Job row … every state change emits an event; runs gain their job and part | 3, 9, 10, 11; and `core/tests/test_jobs.py` (the row, its events, the run's job and node) |
| 2. Steps, not lifecycles: manager steps and agents are runs; a reconciler-style read starts the next step; option 1 / option 3 | 9, 11; and `test_jobs.py` (`test_every_agent_ended_starts_the_report_step…`, `test_a_continue_job_resumes_one_manager_conversation…`, `test_the_liveness_sweep_resumes_a_lost_job_run…`) |
| 3. Manager seat | 12; and `test_teams.py`, `test_jobs.py` (`test_a_web_job_starts_its_plan_step_as_a_manager_run_on_the_manager_seat`) |
| 4. Plan card: nodes, sizes, briefs one click away; merge, drop, add; Run; Revise with a note; shown where the user's cards show | 2, 3, 4, 5, 6, 7, 8, 9, 11 |
| 5. Agents as app runs: read-only, the role's seat, no checkout lock, refused outside the run step or for an unknown node | none in a browser: `test_jobs.py` (`test_agents_start_in_the_run_step_read_only_on_their_roles_seat`), `pipeline/tests/test_definitions.py` (`test_a_jobs_runs_take_no_checkout_slot…`) |
| 6. Auth: a manager run's token, bound to its session, its job's verbs only, gone when it ends; a terminal job uses its conversation's session | none in a browser: `test_jobs.py` (`test_the_job_token_is_bound_to_its_session…`, `test_a_terminal_job_is_the_same_job_driven_by_its_conversation`) |
| 7. Terminal jobs: `jsw job start --drive terminal`; the plan answered in chat; Take over | none in a browser: `test_jobs.py` (terminal tests), `jsw.test.sh` (§12, jobs) |
| 8. Report: `jsw job report FILE`, in the notes folder, linked, copied | none here (Setup runs no manager): `test_jobs.py` (`test_every_agent_ended_starts_the_report_step_and_its_report_ends_the_job`); the proof job's page in the PR |
| 9. Job page and list | 1, 3, 9, 10 |
| 10. Conversation grid: one component, tiles live, cards in place, opening the transcript | 9, 10 (tiles); `blocks/conversations/ConversationGrid` tests and gallery; `views/jobs/jobs.test.tsx` (cards in a tile, the transcript dialog, a run first seen queued and next ended still read, a card answered in place taking its tile out of "Waiting for you"); the proof's live screenshots in the PR |
| 11. jsw verbs and §14 | none in a browser: `jsw.test.sh`, `check-contracts.sh`, `jira-api-reference.md` §14 |
| 12. Docs | none in a browser: `docs/architecture.md` §6 *Jobs*, `docs/events.md` *Jobs*, the workspace's `docs/agent-operations.md` *Jobs* |
| 13. Tests | none in a browser: the suites above |
| 14. Proof: a small real job end to end, shown live | none in this plan (it spends a model): the PR's proof (two jobs on instance 131) |
| Resumable by itself (the lead's note) | none in a browser: `test_jobs.py` (the usage limit, a lost run once, the sweep after a restart, the work's own failure, Retry) |
