# QA plan: JSW-67 — Frontend live state: run panels keyed by run, live Setup, merge screen and Resources, the dead refresh chain gone

## Instance

- N: the worktree's (`instance.sh lookup` in the worktree; 168 when this plan was written)
- URLs: frontend `http://i<N>.localhost:<frontend port>` · api `http://i<N>.localhost:<api port>` (`./stack status --instance <N>` prints both; 168: frontend `http://i168.localhost:23503`, api `http://i168.localhost:23501`)
- Start: `./stack start --instance <N>` from the workspace root
- Login: the instance's UI-check staff user (`JSW_UI_CHECK_USER` in the main checkout's `jira-sdlc-web/backend/.env.local`; its password is `JSW_UI_CHECK_PASSWORD` there, never shown)

## Setup

1. From the worktree root, make a scratch project `qa-live` in the instance's own database: a finished survey run on
   its Setup tab, and an issue worktree row `QAL-1` whose latest QA run passed. Nothing runs (every session id is one
   Claude Code doesn't have):

   ```bash
   N=$(bash jira-sdlc-plugin/plugins/jira-sdlc/skills/_shared/scripts/posix/instance.sh lookup --checkout "$PWD" | sed -n 's/^instance=//p')
   R="$HOME/.local/state/jsw/i$N/qa-live/repo"; mkdir -p "$R"
   git -C "$R" init -q -b main 2>/dev/null; git -C "$R" -c user.name=qa -c user.email=qa@localhost commit -q --allow-empty -m first
   ( set -a; . "$HOME/.local/state/jsw/i$N/env"; set +a; cd jira-sdlc-web/backend/server \
     && ../../venv/bin/python manage.py shell -c "
   from datetime import timedelta
   from django.utils import timezone
   from core.models import Instance, Project, Run
   p, _ = Project.objects.get_or_create(slug='qa-live', defaults={'name': 'QA live', 'repo_path': '$R'})
   now = timezone.now()
   i, _ = Instance.objects.get_or_create(project=p, worktree_path='$R', defaults={
       'kind': 'issue', 'branch': 'feature/QAL-1-live', 'issue_key': 'QAL-1', 'state': 'absent', 'checked_at': now})
   Run.objects.create(project=p, kind='survey', status='done', outcome='written', exit_code=0, session_id='qa-none-survey',
                      started=now - timedelta(minutes=30), finished=now - timedelta(minutes=25), marker='STACK DOC WRITTEN')
   Run.objects.create(project=p, kind='qa', instance=i, issue_key='QAL-1', checkout_path='$R', status='done', outcome='qa_passed',
                      marker='QA PASSED 2/2', exit_code=0, session_id='qa-none-qa', started=now - timedelta(minutes=20),
                      finished=now - timedelta(minutes=18))
   print('project qa-live instance', i.pk)" )
   ```

   It prints `project qa-live instance <I>`.

2. Keep this command at hand for steps 2 and 5 (don't run it yet). It records a run started "elsewhere", the way
   another tab, `jsw` or a landing would, and emits its event. The run is recorded as already running with no worker
   behind it, so nothing starts a Claude session for it (a queued row would be started: never queue one here), and
   the app finishes it as lost about a minute later. `KIND=survey` makes a Setup survey run, `KIND=qa` a QA run in
   `QAL-1`'s worktree; each prints `queued <id>`:

   ```bash
   N=$(bash jira-sdlc-plugin/plugins/jira-sdlc/skills/_shared/scripts/posix/instance.sh lookup --checkout "$PWD" | sed -n 's/^instance=//p')
   ( set -a; . "$HOME/.local/state/jsw/i$N/env"; set +a; cd jira-sdlc-web/backend/server \
     && ../../venv/bin/python manage.py shell -c "
   from django.db import transaction
   from django.utils import timezone
   from core.events import emit
   from core.models import Instance, Project, Run
   p = Project.objects.get(slug='qa-live'); now = timezone.now()
   with transaction.atomic():
       if '$KIND' == 'survey':
           r = Run.objects.create(project=p, kind='survey', status='running', started=now, note='Started elsewhere', session_id='qa-none-s2')
           emit('setup_run.queued', r, {'kind': 'survey', 'by': 'qa', 'revises': None, 'key': '', 'profile': None})
       else:
           i = Instance.objects.get(project=p, issue_key='QAL-1')
           r = Run.objects.create(project=p, kind='qa', instance=i, issue_key='QAL-1', checkout_path=i.worktree_path, status='running',
                                  started=now, note='Started elsewhere', session_id='qa-none-q2')
           emit('run.queued', r, {'kind': 'qa', 'by': 'qa', 'revises': None, 'key': 'QAL-1', 'profile': None})
   print('queued', r.pk)" )
   ```

## Steps

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | sign in, open `http://i<N>.localhost:<frontend port>/projects/qa-live/setup/stack` | under "The stack", the "Survey" step's badge reads "Finished" and its outcome "Written"; no "Stop the run" button on it | screenshot, console | `jira-sdlc-web/frontend/src/views/projects/SetupRunsPanel.tsx`, `jira-sdlc-web/frontend/src/views/projects/useSetupRun.ts` |
| 2 | leave the page open, and run Setup 2's command with `KIND=survey` | within 5 seconds, without reloading the page, the "Survey" step's badge reads "Running", the step shows "Note: Started elsewhere", and a "Stop the run" button appears on it; the "Stack" step is unchanged (about a minute later the run reads "Failed", lost: expected for this setup) | screenshot, console | `jira-sdlc-web/frontend/src/views/projects/useSetupRun.ts`, `jira-sdlc-web/frontend/src/views/shared/useEventRefresh.ts` |
| 3 | open `http://i<N>.localhost:<frontend port>/projects/qa-live/instances` | a row "QAL-1" is listed | screenshot, console | `jira-sdlc-web/frontend/src/views/projects/InstancesTab.tsx` |
| 4 | click the "QAL-1" row to open it | inside it, the "QA" panel shows the outcome "QA passed" with "QA PASSED 2/2"; no "Stop the run" button in that panel | screenshot | `jira-sdlc-web/frontend/src/views/projects/InstancesTab.tsx`, `jira-sdlc-web/frontend/src/views/projects/QaRunPanel.tsx`, `jira-sdlc-web/frontend/src/views/projects/SkillRunPanel.tsx` |
| 5 | leave the row open, and run Setup 2's command with `KIND=qa` | within 5 seconds, without reloading or reopening the row, the "QA" panel no longer shows "QA passed": its badge reads "Running", it shows "Note: Started elsewhere" and a "Stop the run" button (disabled, with a hint, when this instance may not act on that worktree); about a minute later it reads "Failed", lost: expected for this setup | screenshot, console | `jira-sdlc-web/frontend/src/views/projects/InstancesTab.tsx`, `jira-sdlc-web/frontend/src/views/projects/QaRunPanel.tsx`, `jira-sdlc-web/frontend/src/views/projects/useSetupRun.ts` |
| 6 | open `http://i<N>.localhost:<frontend port>/resources` and click "Check them now" | the button reads "Checking…" and is disabled; within a minute it reads "Check them now" again and is enabled; the console shows no errors | screenshot, console | `jira-sdlc-web/frontend/src/views/resources/ResourcesMain.tsx`, `jira-sdlc-web/frontend/src/views/shared/pollPeriods.ts` |

## Coverage

| Done when | Steps |
| -- | -- |
| 1. Reproduce each finding before fixing it: a failing test where one can be written (F-1, U-1, F-10, U-6, U-10, F-15), the code path otherwise | none: covered by the seven `(JSW-67)` tests, each run against the unfixed `development` and failing there (the run report lists them) |
| 2. F-1: in a test, a row's QA (or executor, reviewer) run that changes under an open row shows the new run's transcript, cards and Stop without reopening the row; the Setup tab shows a run started elsewhere on its setup_run. event | 1, 2, 4, 5; and `instances.test.tsx` "shows a row's new QA, executor and reviewer runs in the open row…", `setup.test.tsx` "follows a run of its step started elsewhere…" |
| 3. Each of F-2's names is gone, with no caller left (grep in src) | none: covered by the grep in the run report and `yarn build` (a caller left fails the type-check) |
| 4. U-1: run.activity events don't re-read the issue; another station's pull doesn't either | none: covered by `issue.test.tsx` "reads nothing again on a run's activity, or on a pull of a station none of its runs is from" |
| 5. F-10, U-6, U-10, F-14, F-15 as in their Change lines above | 6 (U-6); the rest none: covered by `mergeScreen.test.tsx` (F-10), `resources.test.tsx` (U-6), `activeJobs.test.tsx` (U-10), `setup.test.tsx` "drops a read answered after a newer one…" (F-15), `yarn build` (F-14: the options' type) |
| 6. Out of scope, other issues of the review | none: nothing to check |
| 7. The docs that claim it become true | none: covered by review of the diff (`useEventRefresh`, `ResourcesMain`, `docs/architecture.md`) |
| 8. cd jira-sdlc-web/frontend && yarn test:run && yarn lint && yarn build pass | none: run by the executor, results in the run report |
