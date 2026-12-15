# QA plan: JSW-75 — Issues under an epic: an Epic parent is never a story, and the assigner files work under an epic

## Instance

- N: the worktree's (`instance.sh lookup` in the worktree; 10 when this plan was written)
- URLs: frontend `http://i<N>.localhost:<frontend port>` · api `http://i<N>.localhost:<api port>` (`./stack status --instance <N>` prints both; 10: frontend `http://i10.localhost:23029`, api `http://i10.localhost:23027`)
- Start: `./stack start --instance <N>` from the workspace root
- Login: the instance's UI-check staff user (`JSW_UI_CHECK_USER` in the main checkout's `jira-sdlc-web/backend/.env.local`; its password is `JSW_UI_CHECK_PASSWORD` there, never shown)

## Setup

1. From the worktree root, make a scratch project `qa-epic` in the instance's own database: an Epic `QAE-1` holding a
   story `QAE-2` (a Story with two sub-tasks, `QAE-3` and `QAE-4`, `QAE-4` depending on `QAE-3`), a Task `QAE-5` and a
   Story `QAE-6` with no sub-tasks; the story's plan as if `repos.sh plan` had read it. The project has no Jira key and
   its checkout no `.jst/`, so nothing here reaches Jira or GitHub:

   ```bash
   N=$(bash jira-sdlc-plugin/plugins/jira-sdlc/skills/_shared/scripts/posix/instance.sh lookup --checkout "$PWD" | sed -n 's/^instance=//p')
   R="$HOME/.local/state/jsw/i$N/qa-epic/repo"; mkdir -p "$R"
   git -C "$R" init -q -b development 2>/dev/null; git -C "$R" -c user.name=qa -c user.email=qa@localhost commit -q --allow-empty -m first
   ( set -a; . "$HOME/.local/state/jsw/i$N/env"; set +a; cd jira-sdlc-web/backend/server \
     && ../../venv/bin/python manage.py shell -c "
   from django.utils import timezone
   from core.models import JiraIssue, Project, Story
   p, _ = Project.objects.get_or_create(slug='qa-epic', defaults={'name': 'QA epic', 'repo_path': '$R'})
   for key, summary, kind, parent, blocks, blocked_by in (
           ('QAE-1', 'Epics in the app', 'Epic', '', [], []),
           ('QAE-2', 'A story under the epic', 'Story', 'QAE-1', [], []),
           ('QAE-3', 'Its first piece', 'Subtask', 'QAE-2', ['QAE-4'], []),
           ('QAE-4', 'Its second piece', 'Subtask', 'QAE-2', [], ['QAE-3']),
           ('QAE-5', 'A task under the epic', 'Task', 'QAE-1', [], []),
           ('QAE-6', 'A lone story under the epic', 'Story', 'QAE-1', [], [])):
       JiraIssue.objects.update_or_create(key=key, defaults={'project': p, 'summary': summary, 'type': kind, 'status': 'In Progress',
                                                             'parent_key': parent, 'blocks': blocks, 'blocked_by': blocked_by})
   Story.objects.update_or_create(project=p, issue_key='QAE-2', defaults={'plan_exit': 0, 'plan_error': '', 'plan_read_at': timezone.now(),
       'plan': {'story': 'QAE-2', 'branch': 'feature/QAE-2-a-story-under-the-epic', 'state': 'collecting', 'reason': '0 of 2 features merged', 'error': '',
                'features': [{'key': 'QAE-3', 'state': 'ready', 'reason': 'no branch yet: repos.sh cut QAE-3'},
                             {'key': 'QAE-4', 'state': 'blocked', 'reason': 'by QAE-3'}]}})
   print('epic QAE-1 ready')" )
   ```

   It prints `epic QAE-1 ready`. Sign in as the UI-check user before step 1.

## Steps

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | open `http://i<N>.localhost:<frontend port>/stories/QAE-2` | the heading reads "Story QAE-2", and the "Features" list shows QAE-3 and QAE-4 (QAE-4 "depends on QAE-3") | screenshot, console | `jira-sdlc-web/backend/server/core/stories.py`, `jira-sdlc-web/frontend/src/views/stories/**` |
| 2 | open `http://i<N>.localhost:<frontend port>/issues/QAE-2` | the header has an "Its story page" button; the "Parent" field reads "QAE-1" | screenshot | `jira-sdlc-web/backend/server/core/issue_work.py`, `jira-sdlc-web/frontend/src/views/issues/IssueMain.tsx` |
| 3 | open `http://i<N>.localhost:<frontend port>/issues/QAE-5` | no "Its story page" button in the header; the "Parent" field reads "QAE-1"; the "Type" field reads "Task" | screenshot | `jira-sdlc-web/backend/server/core/stories.py`, `jira-sdlc-web/frontend/src/views/issues/IssueMain.tsx` |
| 4 | open `http://i<N>.localhost:<frontend port>/stories/QAE-1` | the page reads "QAE-1 isn't a story here (a Jira Story with sub-tasks, as the Jira sync last read it)." | screenshot | `jira-sdlc-web/backend/server/core/stories.py`, `jira-sdlc-web/frontend/src/locales/en.ts` |
| 5 | open `http://i<N>.localhost:<frontend port>/stories/QAE-6` | the page reads "QAE-6 isn't a story here (a Jira Story with sub-tasks, as the Jira sync last read it)." | screenshot | `jira-sdlc-web/backend/server/core/stories.py`, `jira-sdlc-web/frontend/src/locales/en.ts` |
| 6 | open `http://i<N>.localhost:<api port>/api/v1/stories/QAE-5/` | a 404 whose `error` reads "QAE-5 isn't a story here (a Jira Story with sub-tasks, as the Jira sync last read it)" | response | `jira-sdlc-web/backend/server/core/story_views.py`, `jira-sdlc-web/backend/server/core/stories.py` |
| 7 | open `http://i<N>.localhost:<frontend port>/issues/QAE-3` | the "Parent" field reads "QAE-2" (the feature's story, not the epic) | screenshot | `jira-sdlc-web/frontend/src/views/issues/IssueMain.tsx` |

## Coverage

| Done when | Steps |
| -- | -- |
| A Task, Bug or Story whose parent is an Epic runs the whole flow as if it had no parent: the executor, the reviewer, pr_base.sh (PR base not the epic), repos.sh plan and cut, the app's is_story, landing, merge by policy and teams. A Story with sub-tasks under an Epic is a story (its page, plan, start, landing). | 1, 2, 3, 4, 5, 6, 7; the flow itself: none: covered by `core/tests/test_stories.py` (`test_an_epic_parent_is_never_a_story_…`, `…_no_merge_base_and_no_request_…`, `test_a_story_under_an_epic_lands_…`), the plugin's `check-repos.sh` (a story under an Epic planned and cut) and `pr_base.sh` run live on an Epic-parented Task |
| jira.sh can set and clear an issue's epic (issue edit --parent KEY / --no-parent, or a dedicated verb), POSIX and win ports, with its contract case. | none: covered by `check-contracts.sh` (`jira/epic-set`, `epic-clear`, `epic-both`), the web's `test_contracts.py`, and both ports run live against Jira |
| The assigner files under an epic: when the request names one (a line such as "Epic: <KEY>"), the single issue or the story is created with --parent <EPIC-KEY>, refused when that key isn't an Epic of the project; its report names the epic. No epic named: as today. Creating an epic is not the assigner's (F2's app does it). | none: a skill's instructions (`jira-task-assigner` step 6, `stories.md`); its epic check was run live on an Epic, a Task, a Story and a missing key |
| The app's Jira sync keeps each issue's parent and type as now; an Epic's children are its issues with parent_key == the epic (no new Jira field read). | none: no change to `core/jira_sync.py`; covered by its existing tests |
| Tests: web tests for the rule (an Epic-parented Task, Story, Story with sub-tasks); the plugin's check-repos.sh, check-contracts.sh, the posix/win parity of every touched script, check-skill-size.sh. | none: run by the executor, in its report |
