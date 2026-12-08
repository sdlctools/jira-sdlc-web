# QA plan: JSW-92 — Stories machine 5: the app on the machine

## Instance

- N: the worktree's (`instance.sh lookup` in the worktree; 72 when this plan was written)
- URLs: frontend `http://i<N>.localhost:<frontend port>` · api `http://i<N>.localhost:<api port>` (`./stack status --instance <N>` prints both; 72: frontend `http://i72.localhost:23215`, api `http://i72.localhost:23213`)
- Start: `./stack start --instance <N>` from the workspace root
- Login: the instance's UI-check staff user (`JSW_UI_CHECK_USER` in the main checkout's `jira-sdlc-web/backend/.env.local`; its password is `JSW_UI_CHECK_PASSWORD` there, never shown)

## Setup

1. From the worktree root, make a scratch project `qa-story` in the instance's own database: a Jira Story `QST-10`
   with features `QST-11` (merged), `QST-12` (ready, depending on `QST-11`) and `QST-13` (cut already by a landing's
   advance, its executor due, no run of it yet), the story machine's answers for them as
   the sync would keep them (`MachineAnswer`, `Story.plan`): its QA required, round 1 failed with one open finding
   (`10231`), the machine asking you to confirm fixes, the landing lock held for the story
   (`JST_STORY_QA_ON_REFRESH=hold`); one finished QA run of the story. It prints `ready`:

   ```bash
   N=$(bash jira-sdlc-plugin/plugins/jira-sdlc/skills/_shared/scripts/posix/instance.sh lookup --checkout "$PWD" | sed -n 's/^instance=//p')
   R="$HOME/.local/state/jsw/i$N/qa-story/repo"; mkdir -p "$R"
   git -C "$R" init -q -b main 2>/dev/null; git -C "$R" -c user.name=qa -c user.email=qa@localhost commit -q --allow-empty -m first
   ( set -a; . "$HOME/.local/state/jsw/i$N/env"; set +a; cd jira-sdlc-web/backend/server \
     && ../../venv/bin/python manage.py shell -c "
   from django.utils import timezone
   from core.models import JiraIssue, MachineAnswer, Project, Run, Story
   p, _ = Project.objects.get_or_create(slug='qa-story', defaults={'name': 'QA story', 'repo_path': '$R', 'jira_key': 'QST'})
   JiraIssue.objects.update_or_create(project=p, key='QST-10', defaults={'summary': 'The QA story', 'type': 'Story', 'status': 'In Progress'})
   JiraIssue.objects.update_or_create(project=p, key='QST-11', defaults={'summary': 'The model', 'type': 'Subtask', 'parent_key': 'QST-10', 'status': 'In Review'})
   JiraIssue.objects.update_or_create(project=p, key='QST-12', defaults={'summary': 'The page', 'type': 'Subtask', 'parent_key': 'QST-10', 'status': 'To Do', 'blocked_by': ['QST-11']})
   JiraIssue.objects.update_or_create(project=p, key='QST-13', defaults={'summary': 'The docs', 'type': 'Subtask', 'parent_key': 'QST-10', 'status': 'In Progress'})
   now = timezone.now()
   MachineAnswer.objects.update_or_create(project=p, issue_key='QST-10', defaults={'kind': 'story', 'state': 'collecting', 'read_at': now, 'answer': {'state': 'collecting', 'notice': '-'}})
   MachineAnswer.objects.update_or_create(project=p, issue_key='QST-11', defaults={'kind': 'feature', 'story': 'QST-10', 'state': 'merged', 'read_at': now, 'answer': {'state': 'merged', 'notice': 'ready-for-done'}})
   MachineAnswer.objects.update_or_create(project=p, issue_key='QST-12', defaults={'kind': 'feature', 'story': 'QST-10', 'state': 'ready', 'read_at': now, 'answer': {'state': 'ready', 'notice': '-'}})
   MachineAnswer.objects.update_or_create(project=p, issue_key='QST-13', defaults={'kind': 'feature', 'story': 'QST-10', 'state': 'in-progress', 'read_at': now, 'answer': {'state': 'in-progress', 'notice': '-'}})
   Story.objects.update_or_create(project=p, issue_key='QST-10', defaults={'plan_read_at': now, 'plan_exit': 0, 'plan_error': '', 'plan': {
       'story': 'QST-10', 'branch': 'feature/QST-10-the-qa-story', 'state': 'failed', 'action': 'confirm-fixes', 'who': 'user', 'code': '-',
       'qa': 'required', 'round': 1, 'rounds': 3, 'findings': 1, 'waiting': [{'key': 'QST-12', 'reason': 'waits for its Start'}],
       'open_findings': [{'id': '10231', 'first': 'Finding: the total is wrong'}], 'qa_result': 'failed',
       'plans': [{'plan': 'QST-11', 'result': 'failure'}], 'hold': {'state': 'held', 'since': '2026-12-08T20:00:00Z'},
       'features': [
         {'key': 'QST-11', 'kind': 'feature', 'state': 'merged', 'action': '-', 'who': '-', 'code': '-', 'by': [], 'reason': 'merged into the story'},
         {'key': 'QST-12', 'kind': 'feature', 'state': 'ready', 'action': 'cut', 'who': 'user', 'code': '-', 'by': [], 'reason': 'ready: cut it'},
         {'key': 'QST-13', 'kind': 'feature', 'state': 'in-progress', 'action': 'execute', 'who': 'model', 'code': '-', 'by': [], 'reason': 'cut, no PR yet'}]}})
   Run.objects.get_or_create(project=p, kind='qa', issue_key='QST-10', defaults={'status': 'done', 'outcome': 'failed',
       'marker': 'QA FAILED 1/3: the total is wrong', 'note': 'issue=QST-11\n', 'requested_by': 'qa'})
   print('ready')
   " )
   ```

## Steps

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | sign in, then open `<frontend>/stories/QST-10` | the heading reads "Story QST-10"; the page shows the branch `feature/QST-10-the-qa-story` | screenshot, console | `frontend/src/views/stories/StoryMain.tsx` |
| 2 | look at the story's state line | it reads the machine's layer-2 state for `failed` ("QA failed") | screenshot | `frontend/src/views/stories/StoryMain.tsx`, `backend/server/core/stories.py` |
| 3 | look under the branch line | an info box titled "Ready for Done" reads "QST-11 merged: move them to Done in Jira (nothing moves them for you)." | screenshot | `frontend/src/views/stories/StoryMain.tsx`, `frontend/src/locales/en.ts`, `backend/server/core/stories.py` |
| 4 | look at the features graph | three features: `QST-11` merged, `QST-12` ready, `QST-13` in progress, and `QST-12` "depends on QST-11" | screenshot | `frontend/src/views/stories/StoryMain.tsx` |
| 4a | look at `QST-12`'s and `QST-13`'s rows | each has a "Start" button (`QST-13` is cut already, its executor not run: its Start queues the executor only); `QST-11` has none. Don't click them | screenshot | `frontend/src/views/stories/StoryMain.tsx`, `backend/server/core/stories.py` (`startable`) |
| 5 | look at the story's reason line | it reads "QST-12: waits for its Start" | screenshot | `backend/server/core/stories.py` |
| 6 | scroll to "Story QA" | it reads "QA required · round 1 of 3 · on the story's heads: failed" and a link "the project's story QA settings"; "Open findings: 1" lists "Finding: the total is wrong" with a Dismiss button; "QA failed: its open findings go into a fixes feature, once you confirm it." with a "Confirm fixes" button; a "Land without passing QA" button; under "QA runs, every round" one run: "run <id> · QST-11's plan · failed · <date> · QA FAILED 1/3: the total is wrong" | screenshot | `frontend/src/views/stories/StoryMain.tsx`, `backend/server/core/stories.py` |
| 7 | click the run's "run <id>" link | the story's issue page opens on its QA tab (`/issues/QST-10/qa`), the run's panel shown | screenshot | `frontend/src/views/stories/StoryMain.tsx` |
| 8 | back on the story, click Dismiss on the finding | a "Why (written on the story)" field appears and "Dismiss the finding" stays disabled while it is empty | screenshot | `frontend/src/views/stories/StoryMain.tsx` |
| 9 | type `not this story's` and click "Dismiss the finding" | no error box; under "Steps" a new row "Dismiss finding 10231 · queued" (or running / failed: the scratch project has no plugin set-up, so the plugin's command can't finish; it never reads done) | screenshot | `backend/server/core/story_views.py`, `backend/server/core/stories.py` |
| 10 | click "Land without passing QA" | a field "Why it lands without passing QA (written on the story)" and a disabled "Record the override"; type `staging is down` and click it: a Steps row "Land without passing QA · queued" (or running / failed, as in 9) | screenshot | `frontend/src/views/stories/StoryMain.tsx` |
| 10a | scroll to "QA and landing" | under the landing it reads "The landing lock is held for this story's QA since <a date and time>: nothing else lands into development until it lands." with a "Release the hold" button | screenshot | `frontend/src/views/stories/StoryMain.tsx`, `backend/server/core/machine.py` |
| 10b | click "Release the hold" | a field "Why it is released (written on the story)" and a disabled "Release"; type `abandoned` and click it: the field closes, no error box, and a Steps row "Release the landing hold · queued" (or running / failed, as in 9) | screenshot | `frontend/src/views/stories/StoryMain.tsx`, `backend/server/core/stories.py` |
| 11 | click "the project's story QA settings" | `/projects/qa-story/setup/merging` opens; a "Story QA" section with four fields: "QA on a story (JST_QA)", "When development moved before the Land (JST_STORY_QA_ON_REFRESH)", "Failed rounds before it stops (JST_STORY_QA_ROUNDS)", "A landing hold's backstop, in seconds (JST_QA_HOLD_TTL)"; Save disabled | screenshot | `frontend/src/views/projects/StoryQaPanel.tsx` |
| 12 | type `2` into "Failed rounds before it stops" and click Save | a "Story QA settings saved" message; the field keeps `2` after a reload | screenshot | `backend/server/core/setup_views.py`, `backend/server/core/jst_config.py` |
| 13 | type `0` into the same field and click Save | an error box naming the field ("a whole number, 1 or more"); after a reload it still reads `2` | screenshot | `backend/server/core/jst_config.py` |
| 14 | switch the language to Hebrew and open `<frontend>/stories/QST-10` | the box title reads "מוכן ל-Done"; the QA section's title reads "QA של הסיפור"; `QST-11` still reads left-to-right; the page mirrors (the sidebar on the right) | screenshot | `frontend/src/locales/he.ts` |
| 15 | back in English, open `<frontend>/stories/QST-12` | a not-a-story message (QST-12 is a feature, not a story), no crash | screenshot, console | `frontend/src/views/stories/StoryMain.tsx` |

## Coverage

| Done when | Steps |
| -- | -- |
| the app reads states and actions from the machine (scope 1) | 2, 4, 5 |
| "ready for Done" notices on the story page (scope 3) | 3, 14 |
| findings with dismiss (a reason), confirm-fixes, Land without passing QA with a reason (scope 3) | 6, 8, 9, 10 |
| the QA section with every round: each run's plan, result and report line, opening in the QA tab (its steps, screenshots, report, findings checked) (scope 3) | 6, 7 |
| the project's QA settings, the .jst/ keys of step 3d, edited in project settings (scope 3) | 11, 12, 13 |
| the landing hold and its Release button, the user's release-hold through the confirmed entry (round 5) | 10a, 10b |
| the lead edits a story's dependencies (`jsw story KEY depends`, the plan scope; the user's decision, round 5) | none in a browser: covered by core/tests/test_stories.py (the lead's write, its refusals: a cycle, a started feature, a feature not read) and jsw.test.sh |
| the waits with their reasons (scope 3) | 5 |
| a feature merge or advance already cut starts its executor under the grant or Start (review run 571, finding 2) | 4a; the grant, the executor queued with no cut, and the story's script step (`advance`, finding 1): core/tests/test_stories.py |
| the story page works on a real story in the dev stack, with screenshots in the PR | 1 to 15 on the scratch story; a real story's run is the reviewer's |
| the app's landing calls the same merge and lander as headless (scope 2) | none: no UI. Covered by core/tests/test_landing.py, test_merge_policy.py, test_contracts.py (repos-merge) and check-machine.sh section 14 |
| one app-confirmed entry for every user-gated command (the user's decision, round 4) | none in a browser (9 and 10 show the click queues the command's step): covered by core/tests/test_entries.py (the sweep per command: confirmed, unknown, used, another key's, another command's, a wrong secret, an agent's session, the lead, a conversation, its step or landing ended) and check-machine section 14 (each refusal per command, each confirmed command run) |
| cutover for work in flight (scope 4) | none: migration 0057; decisions in docs/architecture.md (round 5: no backfill of story QA clearance) |
| item 162 | none: covered by test_landing.py `test_a_workflow_run_on_push_and_on_pull_request_counts_twice_and_a_rerun_is_pending` |
| the issue-level conflict pause decided by the machine's state | none: covered by test_conflicts.py, test_resolutions.py, test_issue_stages.py |
