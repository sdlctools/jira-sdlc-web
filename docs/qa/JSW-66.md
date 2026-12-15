# QA plan: JSW-66 — Job page: mark the plan node whose run waits on an ask

## Instance

- N: the worktree's (`instance.sh lookup` in the worktree; 84 when this plan was written)
- URLs: frontend `http://i<N>.localhost:<frontend port>` · api `http://i<N>.localhost:<api port>` (`./stack status --instance <N>` prints both; 84: frontend `http://i84.localhost:23251`, api `http://i84.localhost:23249`)
- Start: `./stack start --instance <N>` from the workspace root
- Login: the instance's UI-check staff user (`JSW_UI_CHECK_USER` in the main checkout's `jira-sdlc-web/backend/.env.local`; its password is `JSW_UI_CHECK_PASSWORD` there, never shown). Steps 1–8 need no sign-in; step 9 does.

## Setup

1. From the worktree root, make a scratch project under the instance's home and, in the instance's own database, a
   running job with three agents running: node A waits on nothing, node B waits on two asks (a question, then a Bash
   permission), node "צומת ג" (id `c`) waits on one Write permission. No process runs behind them (the session ids are
   fake): nothing is spent.

   ```bash
   N=$(bash jira-sdlc-plugin/plugins/jira-sdlc/skills/_shared/scripts/posix/instance.sh lookup --checkout "$PWD" | sed -n 's/^instance=//p')
   R="$HOME/.local/state/jsw/i$N/qa-asks/repo"; mkdir -p "$R"
   git -C "$R" init -q -b main 2>/dev/null; git -C "$R" -c user.name=qa -c user.email=qa@localhost commit -q --allow-empty -m first
   ( set -a; . "$HOME/.local/state/jsw/i$N/env"; set +a; cd jira-sdlc-web/backend/server \
     && ../../venv/bin/python manage.py shell -c "
   from datetime import timedelta
   from django.utils import timezone
   from core.models import Job, Project, Run, RunAsk
   p, _ = Project.objects.get_or_create(slug='qa-asks', defaults={'name': 'QA asks', 'repo_path': '$R'})
   now = timezone.now()
   plan = [{'id': 'a', 'title': 'Node A', 'size': 10, 'brief': 'Read it.', 'role': 'reviewer'},
           {'id': 'b', 'title': 'Node B', 'size': 10, 'brief': 'Read it.', 'role': 'reviewer'},
           {'id': 'c', 'title': 'צומת ג', 'size': 10, 'brief': 'Read it.', 'role': 'reviewer'}]
   j = Job.objects.create(project=p, title='QA asks: waiting', skill='qa-review', drive='fresh', by='qa', state='running',
                          plan_proposed=plan, plan=plan)
   Run.objects.create(project=p, job=j, kind='manager', job_node='start', role='manager', status='done',
                      started=now - timedelta(minutes=20), finished=now - timedelta(minutes=19), session_id='qa-none-start')
   live = dict(project=p, job=j, kind='agent', role='reviewer', status='running', started=now - timedelta(minutes=5), heartbeat_at=now)
   a = Run.objects.create(job_node='a', session_id='qa-none-a', **live)
   b = Run.objects.create(job_node='b', session_id='qa-none-b', **live)
   c = Run.objects.create(job_node='c', session_id='qa-none-c', **live)
   exp = now + timedelta(hours=3)
   RunAsk.objects.create(setup_run=b, kind='question', tool_use_id='qa-q1', tool_name='AskUserQuestion', expires_at=exp,
       questions=[{'id': 'q1', 'header': 'Scope', 'question': 'Review the plugin too?', 'multi': False,
                   'options': [{'label': 'Yes', 'description': ''}, {'label': 'No', 'description': ''}]}])
   RunAsk.objects.create(setup_run=b, kind='permission', tool_use_id='qa-p1', tool_name='Bash', expires_at=exp,
       input={'command': 'yarn test:run', 'description': 'Run the frontend tests'})
   RunAsk.objects.create(setup_run=c, kind='permission', tool_use_id='qa-p2', tool_name='Write', expires_at=exp,
       input={'file_path': 'docs/notes.md', 'content': 'x'})
   print('job', j.pk, 'runs', a.pk, b.pk, c.pk)" )
   ```

   It prints `job <J> runs <A> <B> <C>`; `<J>` and `<B>` are used below.

2. Keep the three runs alive while you check: a running run with no heartbeat for 45 s is failed by the liveness
   sweep, and its asks expire. Start this in the background (from the worktree root, after step 1) and leave it
   running until the last step; it stops by itself after an hour:

   ```bash
   ( set -a; . "$HOME/.local/state/jsw/i$N/env"; set +a; cd jira-sdlc-web/backend/server \
     && timeout 3600 ../../venv/bin/python manage.py shell -c "
   import time
   from django.utils import timezone
   from core.models import Run
   while True:
       Run.objects.filter(project__slug='qa-asks', status='running').update(heartbeat_at=timezone.now())
       time.sleep(10)" ) >/dev/null 2>&1 &
   ```

## Steps

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | open `http://i<N>.localhost:<frontend port>/projects/qa-asks/jobs/<J>` (light mode, English) | the heading "QA asks: waiting"; beside "Running" at the header's end, an orange chip with an hourglass reading "2 runs wait on an ask" | screenshot, console | `jira-sdlc-web/frontend/src/views/jobs/JobMain.tsx`, `jira-sdlc-web/frontend/src/locales/en.ts` |
| 2 | look at the table under "The plan as it ran", row "Node B" | the row has an orange bar along its left edge; under "Node B b" a second line: an orange bell icon, "Review the plugin too? +1 more" and a link "Answer it"; its State cell reads "Waiting for you" with an orange hourglass | screenshot | `jira-sdlc-web/frontend/src/views/jobs/JobMain.tsx`, `jira-sdlc-web/frontend/src/views/jobs/jobFormat.ts`, `jira-sdlc-web/frontend/src/design-system/patterns/tables/DataTable/**`, `jira-sdlc-web/frontend/src/design-system/components/feedback/AttentionMark/**` |
| 3 | look at the rows "Node A" and "צומת ג" in the same table | "Node A": no bar, no bell, State "Running". "צומת ג": the orange bar on the left, and its second line reads, left to right, the bell, "Write: docs/notes.md", "Answer it"; State "Waiting for you" | screenshot | `jira-sdlc-web/frontend/src/views/jobs/JobMain.tsx`, `jira-sdlc-web/frontend/src/views/jobs/jobFormat.ts` |
| 4 | hover the bell in Node B's row | a tooltip "Waits on an ask" | screenshot | `jira-sdlc-web/frontend/src/design-system/components/feedback/AttentionMark/**` |
| 5 | in the browser's console run `getComputedStyle(document.querySelector('[data-testid="job-node-b-attention"] svg')).animationName` | a name other than `none` (the bell pulses: it fades and comes back about every 1.6 s) | console (quote the value) | `jira-sdlc-web/frontend/src/design-system/components/feedback/AttentionMark/**` |
| 6 | scroll to "Conversations" | the "Node B" tile has an orange bar along its left edge, a bell before its "Reviewer" chip, and under its heading the bold line "Review the plugin too? +1 more"; the "Node A" and "Start step" tiles have neither | screenshot | `jira-sdlc-web/frontend/src/blocks/conversations/ConversationGrid/**`, `jira-sdlc-web/frontend/src/views/jobs/JobMain.tsx` |
| 7 | scroll back up and click "Answer it" in Node B's row | the page scrolls to Node B's tile with its cards "The run asks you" ("Review the plugin too?") and "The run asks to use Bash" in view; the address doesn't change; in the console, `document.activeElement.id` reads `job-run-<B>-asks-region` | screenshot, console (quote the id) | `jira-sdlc-web/frontend/src/views/jobs/JobMain.tsx`, `jira-sdlc-web/frontend/src/blocks/conversations/ConversationGrid/**` |
| 8 | switch to dark mode with the header's sun/moon button, then open `http://i<N>.localhost:<frontend port>/he/projects/qa-asks/jobs/<J>` and switch back to light | dark: the bars, bells and chip are orange on the dark page. Hebrew: the header chip reads "שתי הרצות ממתינות לתשובה על פנייה"; in the table, rows "Node B" and "צומת ג" have the orange bar along their **right** edge; Node B's line reads "Review the plugin too? ועוד 1" and its link "לענות"; the Node B tile's bar is on its right edge | screenshot (one dark, one Hebrew) | `jira-sdlc-web/frontend/src/design-system/components/feedback/AttentionMark/attention.ts`, `jira-sdlc-web/frontend/src/locales/he.ts`, `jira-sdlc-web/frontend/src/design-system/patterns/tables/DataTable/**` |
| 9 | open the English page again, sign in, scroll to the "צומת ג" tile, and click "Allow once" in its card "The run asks to use Write" | within a few seconds: the "צומת ג" row loses its bar, bell and second line, and its State reads "Running"; its tile loses its bar and line; the header chip reads "1 run waits on an ask"; Node B is still marked | screenshot, network | `jira-sdlc-web/frontend/src/views/jobs/JobMain.tsx`, `jira-sdlc-web/frontend/src/views/jobs/useJobRuns.ts` |
| 10 | if the browser offers emulating reduced motion (DevTools → Rendering → "Emulate CSS media feature prefers-reduced-motion: reduce"), turn it on and rerun step 5's console line | `none` (the bell stands still); if the browser offers no such emulation, this step couldn't be performed | console (quote the value) | `jira-sdlc-web/frontend/src/design-system/components/feedback/AttentionMark/**` |

## Coverage

| Done when | Steps |
| -- | -- |
| 1. Plan table: the row of a node whose current run is running with a pending ask is highlighted: a warning-coloured edge and a warning icon, with a gentle pulse that stops under prefers-reduced-motion; its status cell reads the waiting state | 2, 3, 5, 10; and `DataTable.test.tsx` ("marks a row that waits on the reader"), `AttentionMark.test.tsx` |
| 2. The row shows the ask's first line: a question's text, or a permission's tool name and description (else its command or file path); more than one pending ask: the first, plus "+N more" | 2, 3; and `jobFormat.test.ts` (`askSummary`), `jobs.test.tsx` |
| 3. The row has a link that opens the ask on its run: it scrolls to that tile and moves focus to its asks (an in-page anchor, accessible name naming the node) | 7; and `jobs.test.tsx` (the link's name "Answer Frontend's ask", its `href`, the focus) |
| 4. Conversations grid: a tile whose run waits on an ask gets the same marker and the ask's first line; an optional prop of the ConversationTile block, with its gallery demo and a test | 6, 8; and `ConversationGrid.test.tsx`, the gallery's "A tile that waits on an ask" demo |
| 5. The job's header says how many of its runs wait on an ask, pluralised, both catalogs, shown only when above zero | 1, 8, 9; and `jobs.test.tsx` (gone once answered) |
| 6. Live: it updates from the job's existing event refresh; no new poll loop; once a run's log is read its pending asks are the log's, before that the job payload's waiting | 9; and `jobs.test.tsx` ("before the run's log is read, the job's count marks it") |
| 7. Words: "ask" in the UI (en and he catalogs), never "card" or "decision" | 1, 4, 8 |
| 8. Tests: jobs.test.tsx cases (marked row, first line, link target, header count; answered: marker gone); the block's own test; yarn test:run, yarn lint, yarn build pass | none: not a browser check, covered by `yarn test:run`, `yarn lint`, `yarn build` in `jira-sdlc-web/frontend` |
