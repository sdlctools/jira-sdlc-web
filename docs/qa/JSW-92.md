# QA plan: JSW-92 — Stories machine 5: the app on the machine

## Instance

- N: the worktree's (`instance.sh lookup` in the worktree; 72 when this plan was written)
- URLs: frontend `http://i<N>.localhost:<frontend port>` · api `http://i<N>.localhost:<api port>` (`./stack status --instance <N>` prints both; 72: frontend `http://i72.localhost:23215`, api `http://i72.localhost:23213`)
- Start: `./stack start --instance <N>` from the workspace root
- Login: the instance's UI-check staff user (`JSW_UI_CHECK_USER` in the main checkout's `jira-sdlc-web/backend/.env.local`; its password is `JSW_UI_CHECK_PASSWORD` there, never shown)

## Setup

1. From the worktree root, make a scratch project `qa-story` in the instance's own database: a Jira Story `QST-10`
   with features `QST-11` (merged) and `QST-12` (ready, depending on `QST-11`), the story machine's answers for them as
   the sync would keep them (`MachineAnswer`, `Story.plan`), and nothing that runs. It prints `ready`:

   ```bash
   N=$(bash jira-sdlc-plugin/plugins/jira-sdlc/skills/_shared/scripts/posix/instance.sh lookup --checkout "$PWD" | sed -n 's/^instance=//p')
   R="$HOME/.local/state/jsw/i$N/qa-story/repo"; mkdir -p "$R"
   git -C "$R" init -q -b main 2>/dev/null; git -C "$R" -c user.name=qa -c user.email=qa@localhost commit -q --allow-empty -m first
   ( set -a; . "$HOME/.local/state/jsw/i$N/env"; set +a; cd jira-sdlc-web/backend/server \
     && ../../venv/bin/python manage.py shell -c "
   from django.utils import timezone
   from core.models import JiraIssue, MachineAnswer, Project, Story
   p, _ = Project.objects.get_or_create(slug='qa-story', defaults={'name': 'QA story', 'repo_path': '$R', 'jira_key': 'QST'})
   JiraIssue.objects.update_or_create(project=p, key='QST-10', defaults={'summary': 'The QA story', 'type': 'Story', 'status': 'In Progress'})
   JiraIssue.objects.update_or_create(project=p, key='QST-11', defaults={'summary': 'The model', 'type': 'Subtask', 'parent_key': 'QST-10', 'status': 'In Review'})
   JiraIssue.objects.update_or_create(project=p, key='QST-12', defaults={'summary': 'The page', 'type': 'Subtask', 'parent_key': 'QST-10', 'status': 'To Do', 'blocked_by': ['QST-11']})
   now = timezone.now()
   MachineAnswer.objects.update_or_create(project=p, issue_key='QST-10', defaults={'kind': 'story', 'state': 'collecting', 'read_at': now, 'answer': {'state': 'collecting', 'notice': '-'}})
   MachineAnswer.objects.update_or_create(project=p, issue_key='QST-11', defaults={'kind': 'feature', 'story': 'QST-10', 'state': 'merged', 'read_at': now, 'answer': {'state': 'merged', 'notice': 'ready-for-done'}})
   MachineAnswer.objects.update_or_create(project=p, issue_key='QST-12', defaults={'kind': 'feature', 'story': 'QST-10', 'state': 'ready', 'read_at': now, 'answer': {'state': 'ready', 'notice': '-'}})
   Story.objects.update_or_create(project=p, issue_key='QST-10', defaults={'plan_read_at': now, 'plan_exit': 0, 'plan_error': '', 'plan': {
       'story': 'QST-10', 'branch': 'feature/QST-10-the-qa-story', 'state': 'collecting', 'action': 'cut', 'who': 'user', 'code': '-',
       'qa': 'reported', 'round': 0, 'rounds': 3, 'findings': 0, 'waiting': [{'key': 'QST-12', 'reason': 'waits for its Start'}],
       'open_findings': [], 'qa_result': '', 'plans': [],
       'features': [
         {'key': 'QST-11', 'kind': 'feature', 'state': 'merged', 'action': '-', 'who': '-', 'code': '-', 'by': [], 'reason': 'merged into the story'},
         {'key': 'QST-12', 'kind': 'feature', 'state': 'ready', 'action': 'cut', 'who': 'user', 'code': '-', 'by': [], 'reason': 'ready: cut it'}]}})
   print('ready')
   " )
   ```

## Steps

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | sign in, then open `<frontend>/stories/QST-10` | the heading reads "Story QST-10"; the page shows the branch `feature/QST-10-the-qa-story` | screenshot, console | `frontend/src/views/stories/StoryMain.tsx` |
| 2 | look at the story's state line | it reads the machine's layer-2 state for `collecting` ("Collecting features") | screenshot | `frontend/src/views/stories/StoryMain.tsx`, `backend/server/core/stories.py` |
| 3 | look under the branch line | an info box titled "Ready for Done" reads "QST-11 merged: move them to Done in Jira (nothing moves them for you)." | screenshot | `frontend/src/views/stories/StoryMain.tsx`, `frontend/src/locales/en.ts`, `backend/server/core/stories.py` |
| 4 | look at the features graph | two features: `QST-11` merged, `QST-12` ready, and `QST-12` "depends on QST-11" | screenshot | `frontend/src/views/stories/StoryMain.tsx` |
| 5 | look at the story's reason line | it reads "QST-12: waits for its Start" | screenshot | `backend/server/core/stories.py` |
| 6 | switch the language to Hebrew (the header's language switch) and open the same story | the box title reads "מוכן ל-Done"; `QST-11` still reads left-to-right; the page mirrors (the sidebar on the right) | screenshot | `frontend/src/locales/he.ts` |
| 7 | back in English, open `<frontend>/stories/QST-12` | a not-a-story message (QST-12 is a feature, not a story), no crash | screenshot, console | `frontend/src/views/stories/StoryMain.tsx` |

## Coverage

| Done when | Steps |
| -- | -- |
| the app reads states and actions from the machine (scope 1) | 2, 4, 5 |
| "ready for Done" notices on the story page (scope 3) | 3, 6 |
| the story page works on a real story in the dev stack, with screenshots in the PR | 1 to 7 on the scratch story; a real story's run is the reviewer's |
| the app's landing calls the same merge and lander as headless (scope 2) | none: no UI. Covered by core/tests/test_landing.py, test_merge_policy.py, test_contracts.py (repos-merge) and check-machine.sh section 14 |
| the landing is confirmed by the app (the user's decision) | none: covered by test_landing.py `test_the_app_confirms_only_its_own_running_landing_to_the_plugin` and check-machine section 14 |
| cutover for work in flight (scope 4) | none: migration 0057; decisions in docs/architecture.md |
| item 162 | none: covered by test_landing.py `test_a_workflow_run_on_push_and_on_pull_request_counts_twice_and_a_rerun_is_pending` |
| findings, the QA section with rounds, confirm-fixes, the override, the QA settings (scope 3) | not built yet: they wait for the decision on how the app runs the user's story verbs |
