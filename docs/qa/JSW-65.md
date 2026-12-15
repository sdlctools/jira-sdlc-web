# QA plan: JSW-65 — Usage-limit stops: never miss one, and let the user resume now

## Instance

- N: the worktree's (`instance.sh lookup` in the worktree; 81 when this plan was written)
- URLs: frontend `http://i<N>.localhost:<frontend port>` · api `http://i<N>.localhost:<api port>` (`./stack status --instance <N>` prints both; 81: frontend `http://i81.localhost:23242`, api `http://i81.localhost:23240`)
- Start: `./stack start --instance <N>` from the workspace root
- Login: the instance's UI-check staff user (`JSW_UI_CHECK_USER` in the main checkout's `jira-sdlc-web/backend/.env.local`; its password is `JSW_UI_CHECK_PASSWORD` there, never shown)

## Setup

1. From the worktree root, make a scratch project under the instance's home, and in the instance's own database: a
   job paused on the usage limit (its plan run, its start step done, node A's agent stopped on the limit with its
   resume queued for the reset, node B queued behind the hold), and a Setup tab stack run stopped on the limit, its
   reset 3 hours ahead. Every session id is one Claude Code doesn't have, so a run released by a step fails at once
   (`claude --resume` finds no conversation) and nothing is spent:

   ```bash
   N=$(bash jira-sdlc-plugin/plugins/jira-sdlc/skills/_shared/scripts/posix/instance.sh lookup --checkout "$PWD" | sed -n 's/^instance=//p')
   R="$HOME/.local/state/jsw/i$N/qa-limit/repo"; mkdir -p "$R"
   git -C "$R" init -q -b main 2>/dev/null; git -C "$R" -c user.name=qa -c user.email=qa@localhost commit -q --allow-empty -m first
   ( set -a; . "$HOME/.local/state/jsw/i$N/env"; set +a; cd jira-sdlc-web/backend/server \
     && ../../venv/bin/python manage.py shell -c "
   from datetime import timedelta
   from django.utils import timezone
   from core.models import Job, Project, Run
   p, _ = Project.objects.get_or_create(slug='qa-limit', defaults={'name': 'QA limit', 'repo_path': '$R'})
   now = timezone.now(); resets = now + timedelta(hours=3)
   plan = [{'id': 'a', 'title': 'Node A', 'size': 10, 'brief': 'Read it.', 'role': 'reviewer'},
           {'id': 'b', 'title': 'Node B', 'size': 10, 'brief': 'Read it.', 'role': 'reviewer'}]
   j = Job.objects.create(project=p, title='QA limit: paused', skill='qa-review', drive='fresh', by='qa', state='running',
                          plan_proposed=plan, plan=plan)
   Run.objects.create(project=p, job=j, kind='manager', job_node='start', role='manager', status='done',
                      started=now - timedelta(minutes=20), finished=now - timedelta(minutes=19), session_id='qa-none-start')
   a = Run.objects.create(project=p, job=j, kind='agent', job_node='a', role='reviewer', status='failed', outcome='limit_stopped',
                          started=now - timedelta(minutes=15), finished=now - timedelta(minutes=1), session_id='qa-none-a',
                          limit_window='five_hour', limit_resets_at=resets, error='stopped on the usage limit (five_hour)')
   Run.objects.create(project=p, job=j, kind='agent', job_node='a', role='reviewer', revises=a, limit_resume=True,
                      not_before=resets, note='You stopped on the usage limit; continue where you stopped.')
   Run.objects.create(project=p, job=j, kind='agent', job_node='b', role='reviewer', not_before=resets, note='Read it.')
   s = Run.objects.create(project=p, kind='stack', status='failed', outcome='limit_stopped', exit_code=1,
                          started=now - timedelta(minutes=10), finished=now - timedelta(minutes=2), session_id='qa-none-stack',
                          limit_window='five_hour', limit_resets_at=resets, error='stopped on the usage limit (five_hour)')
   print('job', j.pk, 'stack', s.pk)" )
   ```

   It prints `job <J> stack <S>`; `<J>` below is the job's id.

## Steps

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | sign in, open `http://i<N>.localhost:<frontend port>/jobs/list` | in the "Active" section, the row "QA limit: paused" reads, in its State cell, "Paused, resumes at <a time about 3 hours from now>", and beside it a button "Resume now" | screenshot, console | `jira-sdlc-web/frontend/src/views/jobs/JobProgress.tsx`, `jira-sdlc-web/frontend/src/views/projects/RunActivity.tsx`, `jira-sdlc-web/backend/server/core/jobs.py` |
| 2 | hover the row's "Resume now" button | its tooltip begins "Resumes it now, as your word that the usage window is open" | screenshot | `jira-sdlc-web/frontend/src/views/projects/RunActivity.tsx`, `jira-sdlc-web/frontend/src/locales/en.ts` |
| 3 | open `http://i<N>.localhost:<frontend port>/projects/qa-limit/jobs/<J>` | a warning "Paused: the 5-hour usage window. Nodes resume by themselves at <the same time>." with a button "Resume now" in it | screenshot | `jira-sdlc-web/frontend/src/views/jobs/JobMain.tsx` |
| 4 | click that "Resume now" | a message "Job <J> resumes now."; the "Paused: the 5-hour usage window" warning is gone. (Within a minute the released node runs fail, since their sessions don't exist, and the job may then read "Stopped": expected for this setup) | screenshot, network | `jira-sdlc-web/frontend/src/views/jobs/JobMain.tsx`, `jira-sdlc-web/frontend/src/api/jobs.ts`, `jira-sdlc-web/backend/server/core/job_views.py`, `jira-sdlc-web/backend/server/core/jobs.py` |
| 5 | open `http://i<N>.localhost:<api port>/api/v1/events/?types=limit.window_open,job.resumed,run.released&limit=10` | JSON with a `limit.window_open` event whose `payload.by` is the signed-in user's name and `payload.job` is `<J>`, a `job.resumed` event with `"now": true` and the same `by`, and two `run.released` events with `"now": true` | screenshot | `jira-sdlc-web/backend/server/core/jobs.py`, `jira-sdlc-web/docs/events.md` |
| 6 | open `http://i<N>.localhost:<frontend port>/projects/qa-limit/setup/stack` | the stack step's run shows a warning titled "Stopped: usage limit, resets <a date and time about 3 hours from now>" reading "The plan's 5-hour limit stopped this run; it didn't crash.", with two buttons: "Resume after the reset" and "Resume now" | screenshot, console | `jira-sdlc-web/frontend/src/views/projects/RunActivity.tsx`, `jira-sdlc-web/frontend/src/views/projects/SetupRunsPanel.tsx` |
| 7 | click "Resume now" in that warning | the panel shows a new run (queued, or failing within a minute since its session doesn't exist) that reads "Resumes the run that stopped on the usage limit."; no "Resumes after the reset: starts at" line | screenshot, network | `jira-sdlc-web/frontend/src/views/projects/RunActivity.tsx`, `jira-sdlc-web/frontend/src/views/projects/useSetupRun.ts`, `jira-sdlc-web/frontend/src/api/setup.ts`, `jira-sdlc-web/backend/server/core/setup_runs.py`, `jira-sdlc-web/backend/server/core/setup_views.py` |

## Coverage

| Done when | Steps |
| -- | -- |
| A stream whose last result is a task notice after a 429 (with its rejected rate_limit_event) is limit_stopped, with its window and reset | none: covered by `core/tests/test_run_activity.py` (`test_a_429_hidden_behind_a_task_notice_is_still_a_limit_stop`, `test_a_run_whose_last_result_is_a_task_notice_after_the_429_is_limit_stopped`) |
| A job agent run's disallowed tools include Agent (and Task) | none: covered by `core/tests/test_jobs.py` (`test_agents_start_in_the_run_step_read_only_on_their_roles_seat`, `test_agents_never_get_the_sub_agent_tools_back_from_a_project_rule`) |
| Resume now on a limit-stopped job run queues a revision of its session with no not_before, and emits the event with who (by) and now | 7 (a Setup run); job runs: `test_resume_now_on_a_limit_stopped_job_run_resumes_its_session_at_once` |
| Resume now on a held, not-yet-started node (queued with not_before from limit_hold) releases it (not_before = now, run.released with by) | 4, 5 |
| After resume now, limit_hold is None; a second limit stop finishing after the word brings the hold back (limit_hold returns its reset) | 4; the hold coming back: `test_resume_now_releases_the_held_resume_and_nodes_and_a_later_stop_brings_the_hold_back` |
| The lead with run scope may resume; a session without it is refused; staff always may | 4, 7 (staff); the lead and a session without `run`: `test_the_lead_with_run_scope_may_resume_now_a_session_without_it_is_refused` |
| Frontend: tests for the Resume now buttons (paused job, held run); yarn test:run, lint, build pass | 1–4, 6, 7; the held run's button: `src/views/issues/issue.test.tsx` ("offers Resume now beside Resume after the reset, and on the resume waiting for it") |
| Plugin: jsw.test.sh covers both verbs; check-contracts.sh passes | none: covered by `jsw.test.sh` (run resume, job resume) and `scripts/check-contracts.sh` |
