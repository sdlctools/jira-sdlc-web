# QA plan: JSW-87 — Stories machine 3a: the review record end to end (jsw/review)

## Instance

- N: the worktree's (`instance.sh lookup` in the worktree; 222 when this plan was written)
- URLs: frontend `http://i<N>.localhost:<frontend port>` · api `http://i<N>.localhost:<api port>` (`./stack status --instance <N>` prints both; 222: frontend `http://i222.localhost:23665`, api `http://i222.localhost:23663`)
- Start: `./stack start --instance <N>` from the workspace root
- Login: the instance's UI-check staff user (`JSW_UI_CHECK_USER` in the main checkout's `jira-sdlc-web/backend/.env.local`; its password is `JSW_UI_CHECK_PASSWORD` there, never shown)

## Setup

1. From the worktree root, make a scratch project `qa-rec` in the instance's own database, with an issue worktree row
   `QAR-1` and one finished reviewer run whose outcome is `record_invalid` (its heads carried a look-alike status).
   Nothing runs (no session id Claude Code has):

   ```bash
   N=$(bash jira-sdlc-plugin/plugins/jira-sdlc/skills/_shared/scripts/posix/instance.sh lookup --checkout "$PWD" | sed -n 's/^instance=//p')
   R="$HOME/.local/state/jsw/i$N/qa-rec/repo"; mkdir -p "$R"
   git -C "$R" init -q -b main 2>/dev/null; git -C "$R" -c user.name=qa -c user.email=qa@localhost commit -q --allow-empty -m first
   ( set -a; . "$HOME/.local/state/jsw/i$N/env"; set +a; cd jira-sdlc-web/backend/server \
     && ../../venv/bin/python manage.py shell -c "
   from datetime import timedelta
   from django.utils import timezone
   from core.models import Instance, Project, Run
   p, _ = Project.objects.get_or_create(slug='qa-rec', defaults={'name': 'QA record', 'repo_path': '$R'})
   now = timezone.now()
   i, _ = Instance.objects.get_or_create(project=p, worktree_path='$R', defaults={
       'kind': 'issue', 'branch': 'feature/QAR-1-record', 'issue_key': 'QAR-1', 'state': 'absent', 'checked_at': now})
   r = Run.objects.create(project=p, kind='reviewer', instance=i, issue_key='QAR-1', checkout_path='$R', status='done',
                          outcome='record_invalid', exit_code=0, session_id='qa-none-rev1', heads={'.': 'a' * 40},
                          marker='jsw/review on the root aaaaaaaaaaaa isn\'t a record of this app: v1 approved · reviewer · run app:99999',
                          started=now - timedelta(minutes=20), finished=now - timedelta(minutes=18))
   print('project qa-rec run', r.pk)" )
   ```

   It prints `project qa-rec run <id>`.

2. Keep this command for step 3 (don't run it yet): a newer reviewer run of `QAR-1`, approved by its record. It prints
   `approved run <id>`:

   ```bash
   N=$(bash jira-sdlc-plugin/plugins/jira-sdlc/skills/_shared/scripts/posix/instance.sh lookup --checkout "$PWD" | sed -n 's/^instance=//p')
   ( set -a; . "$HOME/.local/state/jsw/i$N/env"; set +a; cd jira-sdlc-web/backend/server \
     && ../../venv/bin/python manage.py shell -c "
   from django.utils import timezone
   from core.models import Instance, Project, Run
   p = Project.objects.get(slug='qa-rec'); i = Instance.objects.get(project=p, issue_key='QAR-1'); now = timezone.now()
   r = Run.objects.create(project=p, kind='reviewer', instance=i, issue_key='QAR-1', checkout_path=i.worktree_path,
                          status='done', outcome='approved', exit_code=0, session_id='qa-none-rev2', heads={'.': 'b' * 40},
                          started=now, finished=now)
   Run.objects.filter(pk=r.pk).update(marker=f'v1 approved · reviewer · run app:{r.pk}')
   print('approved run', r.pk)" )
   ```

## Steps

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | log in, then open `http://i<N>.localhost:<frontend port>/issues/QAR-1/reviewer` | the reviewer's latest run shows a red (failed) badge reading "Record invalid" | screenshot, console | `jira-sdlc-web/frontend/src/views/projects/ReviewerRunPanel.tsx`, `jira-sdlc-web/frontend/src/locales/en.ts` |
| 2 | look beside that badge | the text reads "jsw/review on the root aaaaaaaaaaaa isn't a record of this app: v1 approved · reviewer · run app:99999" | screenshot | `jira-sdlc-web/frontend/src/views/projects/ReviewerRunPanel.tsx` |
| 3 | run Setup 2's command, then reload the page | the latest run's badge reads "Approved" (green), and beside it "v1 approved · reviewer · run app:<the id Setup 2 printed>" | screenshot, console | `jira-sdlc-web/frontend/src/views/projects/ReviewerRunPanel.tsx` |
| 4 | open `http://i<N>.localhost:<frontend port>/projects/qa-rec/setup` | the page loads with no error in the console (the outcome map knows `record_invalid`) | console | `jira-sdlc-web/frontend/src/views/projects/SetupRunsPanel.tsx` |

## Coverage

| Done when | Steps |
| -- | -- |
| record review and decide's use of it are covered by fixtures and by a harness scenario on both layouts, including a stale read right after the write (unknown, then approved) and a look-alike status (record-invalid) | none: covered by `jira-sdlc-plugin/scripts/check-machine.sh` (decide fixtures "reads after writes: …", scenarios "record review (single)" and "record review (workspace)", `--bash32`) |
| the reviewer skill records only through the script and no longer lands; check-skill-size.sh is within budget | none: covered by `jira-sdlc-plugin/scripts/check-skill-size.sh` and the review of `jira-task-reviewer/SKILL.md` |
| the app shows approval from the status | 1, 2, 3; and `core/tests/test_records.py`, `test_reviewer_runs.py` (the outcome read from the record, never the text) |
| the web's tests and test_contracts.py pass at the new pin, check-contracts.sh passes | none: covered by the web CI (`JSW_PLUGIN_REF`) and `jira-sdlc-plugin/scripts/check-contracts.sh` |
| the old verdict line may still be printed until step 6, but the app no longer parses it | none: covered by `test_contracts.py::test_reviewer_verdict[verdict-line]` |
