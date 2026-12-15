# QA plan: JSW-73 — The story in the app: its page with the DAG edited there, features queued when their blockers merge, the story's QA and the Land into development button

## Instance

- N: the worktree's (`instance.sh lookup` in the worktree; 100 when this plan was written)
- URLs: frontend `http://i<N>.localhost:<frontend port>` · api `http://i<N>.localhost:<api port>` (`./stack status --instance <N>` prints both; 100: frontend `http://i100.localhost:23299`, api `http://i100.localhost:23297`)
- Start: `./stack start --instance <N>` from the workspace root
- Login: the instance's UI-check staff user (`JSW_UI_CHECK_USER` in the main checkout's `jira-sdlc-web/backend/.env.local`; its password is `JSW_UI_CHECK_PASSWORD` there, never shown)

## Setup

1. From the worktree root, make a scratch project `qa-story` in the instance's own database: a story `QAS-1` with three
   features (`QAS-2` merged, `QAS-3` ready, depending on `QAS-2`, `QAS-4` blocked, depending on `QAS-3`), its plan as
   if `repos.sh plan` had read it, and the backlog request it was planned from; and `QAS-5`, a single-issue Story (no
   sub-tasks), which is no story. The project has no Jira key and its
   checkout no `.jst/`, so nothing here reaches Jira or GitHub:

   ```bash
   N=$(bash jira-sdlc-plugin/plugins/jira-sdlc/skills/_shared/scripts/posix/instance.sh lookup --checkout "$PWD" | sed -n 's/^instance=//p')
   R="$HOME/.local/state/jsw/i$N/qa-story/repo"; mkdir -p "$R"
   git -C "$R" init -q -b development 2>/dev/null; git -C "$R" -c user.name=qa -c user.email=qa@localhost commit -q --allow-empty -m first
   ( set -a; . "$HOME/.local/state/jsw/i$N/env"; set +a; cd jira-sdlc-web/backend/server \
     && ../../venv/bin/python manage.py shell -c "
   from django.utils import timezone
   from core.models import BacklogRequest, JiraIssue, Project, Story
   p, _ = Project.objects.get_or_create(slug='qa-story', defaults={'name': 'QA story', 'repo_path': '$R'})
   for key, summary, kind, parent, blocks, blocked_by in (
           ('QAS-1', 'Stories on one page', 'Story', '', [], []),
           ('QAS-2', 'The model', 'Subtask', 'QAS-1', ['QAS-3'], []),
           ('QAS-3', 'The page', 'Subtask', 'QAS-1', ['QAS-4'], ['QAS-2']),
           ('QAS-4', 'התיעוד', 'Subtask', 'QAS-1', [], ['QAS-3']),
           ('QAS-5', 'One piece of work', 'Story', '', [], [])):
       JiraIssue.objects.update_or_create(key=key, defaults={'project': p, 'summary': summary, 'type': kind, 'status': 'In Progress',
                                                             'parent_key': parent, 'blocks': blocks, 'blocked_by': blocked_by})
   Story.objects.update_or_create(project=p, issue_key='QAS-1', defaults={'plan_exit': 0, 'plan_error': '', 'plan_read_at': timezone.now(),
       'plan': {'story': 'QAS-1', 'branch': 'feature/QAS-1-stories', 'state': 'collecting', 'reason': '1 of 3 features merged', 'error': '',
                'features': [{'key': 'QAS-2', 'state': 'merged', 'reason': 'o/qa#2 merged into feature/QAS-1-stories'},
                             {'key': 'QAS-3', 'state': 'ready', 'reason': 'no branch yet: repos.sh cut QAS-3'},
                             {'key': 'QAS-4', 'state': 'blocked', 'reason': 'by QAS-3'}]}})
   r, _ = BacklogRequest.objects.get_or_create(project=p, title='Stories in the app', defaults={
       'text': 'Show a **story** with its features in order.', 'status': 'planned', 'issue_keys': ['QAS-1', 'QAS-2', 'QAS-3', 'QAS-4'], 'by': 'qa'})
   print('story QAS-1 request', r.pk)" )
   ```

   It prints `story QAS-1 request <R>`. (Within 15 minutes the instance's sync reads the story's plan again with the
   real `repos.sh`, which can't, so a "The last read of the plan failed" warning may show above the graph from then
   on: the plan shown stays the one set here.)

2. Sign in with the UI-check user (the header's sign-in).

## Steps

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | open `http://i<N>.localhost:<frontend port>/stories/QAS-1` | the heading reads "Story QAS-1"; under it "Stories on one page"; a badge "Collecting features" and "1 of 3 features merged"; "Story branch feature/QAS-1-stories" | screenshot, console | `jira-sdlc-web/frontend/src/views/stories/`, `jira-sdlc-web/backend/server/core/stories.py`, `jira-sdlc-web/backend/server/core/story_views.py` |
| 2 | look at the graph under it | from left to right: a "Story branch" cap, then a card "QAS-2" (badge "merged", "The model"), then "QAS-3" (badge "ready", "The page", a "Start" button), then "QAS-4" (badge "blocked", "התיעוד", "waits for QAS-3", its border dashed), then a dashed "Story QA" cap; the arrow QAS-2 → QAS-3 is solid, QAS-3 → QAS-4 dashed | screenshot | `jira-sdlc-web/frontend/src/design-system/patterns/graphs/DagGraph/` |
| 3 | look at the "Order" section | two lines: "QAS-3 depends on QAS-2" and "QAS-4 depends on QAS-3", each with a remove (×) button; under them "Feature", "depends on", "Depends on" and an "Add" button | screenshot | `jira-sdlc-web/frontend/src/views/stories/StoryMain.tsx` |
| 4 | pick "QAS-3 The page" in "Feature" and "QAS-4 התיעוד" in "Depends on", click "Add" | a red "Not done" alert: "QAS-3 can't depend on QAS-4: that closes a cycle (QAS-3 → QAS-4 → QAS-3, each depending on the next)"; the Order lines are unchanged | screenshot, network | `jira-sdlc-web/backend/server/core/stories.py` |
| 5 | pick "QAS-2 The model" in "Feature" and "QAS-4 התיעוד" in "Depends on", click "Add" | the alert reads "QAS-2 has started (merged): its branch was cut without QAS-4's code, so a new dependency can't hold it any more" | screenshot | `jira-sdlc-web/backend/server/core/stories.py` |
| 6 | in "Start a ready feature", click "Automatically" | the help under it reads "Once a feature's dependencies merge, the app cuts its branch and starts its executor." | screenshot, network | `jira-sdlc-web/frontend/src/views/stories/StoryMain.tsx`, `jira-sdlc-web/backend/server/core/grants.py` |
| 7 | reload the page | "Automatically" is still the chosen one | screenshot | `jira-sdlc-web/backend/server/core/stories.py` |
| 8 | look at "QA and landing" | "The story's own worktree comes once every feature has merged into its branch."; a "Land into development" button, disabled; beside it "the story has no worktree yet" | screenshot | `jira-sdlc-web/frontend/src/views/stories/StoryMain.tsx` |
| 9 | look at the end of the page | "Planned from Stories in the app" (a link) and under it "Show a story with its features in order." with "story" in bold | screenshot | `jira-sdlc-web/frontend/src/views/stories/StoryMain.tsx` |
| 10 | click the "QAS-4" link on its card | the issue page `/issues/QAS-4` opens | screenshot | `jira-sdlc-web/frontend/src/views/stories/StoryMain.tsx` |
| 11 | open `http://i<N>.localhost:<frontend port>/issues/QAS-1` | an "Its story page" button in the header; clicking it opens `/stories/QAS-1` | screenshot | `jira-sdlc-web/frontend/src/views/issues/IssueMain.tsx` |
| 12 | open `http://i<N>.localhost:<frontend port>/projects/qa-story/backlog?request=<R>` (R from Setup) | the request's panel lists "Planned as QAS-1" with an "Open the story page" link; clicking it opens `/stories/QAS-1` | screenshot | `jira-sdlc-web/frontend/src/views/projects/BacklogItemPanel.tsx`, `jira-sdlc-web/backend/server/core/backlog.py` |
| 13 | open `http://i<N>.localhost:<frontend port>/he/stories/QAS-1` | the heading reads "סיפור QAS-1"; the page is right to left, the graph still left to right (QAS-2 at the left, QAS-4 at the right), the badge on QAS-4 reads "חסום" | screenshot | `jira-sdlc-web/frontend/src/locales/he.ts`, `jira-sdlc-web/frontend/src/design-system/patterns/graphs/DagGraph/` |
| 14 | open `http://i<N>.localhost:<frontend port>/settings/lead` | in the away mode boxes, "Land a story into development" is a checkbox that is not disabled (it can be ticked once away mode is on) | screenshot | `jira-sdlc-web/backend/server/core/agents.py`, `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx` |
| 15 | open `http://i<N>.localhost:<api port>/api/v1/stories/QAS-2/` | a 404 whose `error` reads "QAS-2 isn't a story here (a Jira Story with no parent and with sub-tasks, as the Jira sync last read it)" | response | `jira-sdlc-web/backend/server/core/story_views.py` |
| 16 | open `http://i<N>.localhost:<api port>/api/v1/stories/QAS-5/`, then `http://i<N>.localhost:<frontend port>/issues/QAS-5` | the API: a 404 whose `error` reads "QAS-5 isn't a story here (a Jira Story with no parent and with sub-tasks, as the Jira sync last read it)"; the issue page: no "Its story page" button in its header | response, screenshot | `jira-sdlc-web/backend/server/core/stories.py`, `jira-sdlc-web/frontend/src/views/issues/IssueMain.tsx` |

## Coverage

| Done when | Steps |
| -- | -- |
| 1. The Jira sync reads each issue's "blocks" links into the read model; the story's state and each feature's state come from the plugin's repos.sh plan (its contract), never a lifecycle kept in Django. | 1, 2; the sync and the plan read: none: covered by `core/tests/test_stories.py` (`test_the_jira_sync_keeps_each_issues_blocks_links…`, `test_the_plan_is_the_plugins_kept…`, `test_the_story_page_reads_the_kept_plan_and_never_runs_the_plugin`) and `test_contracts.py` (repos-plan, jira-links) |
| 2. The story page: the request planned as a story becomes its page; the DAG as SVG with each feature's state (blocked by which, ready, in progress, in review, approved, merged) and its runs; the story's state (collecting, qa, landing, merged). | 1, 2, 9, 10, 11, 12, 13, 16 (a single-issue Story has no page) |
| 3. Editing the DAG: add or remove a "depends on" edge on the page; it writes the Jira link through jira.sh and refuses a cycle and an edge onto a feature already started; an event per change, with its actor. | 3, 4, 5; the Jira write and its event: none: covered by `test_an_edge_is_written_to_jira_then_the_read_model…` and `test_editing_edges_is_the_users_or_the_leads…` |
| 4. Features queued when their blockers merge: when plan says a feature is ready, the app cuts its branch and worktree from the latest story branch (the plugin's scripted step) and queues its executor run (by the project's policy, or a Start button), in the feature's own instance. | 2 (Start shown on the ready feature), 6, 7; the cut and the run: none: covered by `test_start_cuts_a_ready_feature…`, `test_the_start_features_grant_starts_each_ready_feature_once` |
| 5. Landing features into the story branch from the app: the landing queue accepts a feature PR whose base is the story branch (members, then the workspace pointer on the story branch), with the existing conflict handling; core/landing.py's sub-task refusal is lifted for stories. | none: covered by `test_a_story_lands_from_its_own_worktree…`, `test_a_features_landing_into_the_story_branch_leaves_development_worktrees_not_behind`, and the landing suite (`test_landing.py`, `test_merge_policy.py`) |
| 6. The story's QA: when every feature has merged, the story's worktree and instance are made on the story branch and its QA runs there (the project's QA setting, as for an issue). | 8; the cut and the QA chain: none: covered by `test_a_story_in_qa_gets_its_worktree_and_its_qa_runs_one_feature_plan_after_another`; a single-issue Story held by QA as a Task: `test_a_single_issue_story_is_an_ordinary_issue_never_a_story` |
| 7. "Land into development" on the story page: the user's button, like Merge; an agent (jsw merge or a new verb) lands it only under an explicit grant (merge by policy, or away), refused otherwise with the reason. It lands the story's member PRs and then the workspace landing PR, through the landing queue. | 8, 14; the agent's grant and the landing: none: covered by `test_landing_a_story_is_the_land_story_scope_the_leads_own_away_box`, `test_a_story_lands_from_its_own_worktree…` |
| 8. jsw and docs: jsw shows a story (issue KEY or a story verb) and its plan; docs/agent-operations.md rows for editing edges and landing a story; jira-api-reference §14 updated for any new endpoint. | 15; the verb: none: covered by the plugin's `jsw.test.sh` (section 10b); the docs: read in review |
| 9. Backend tests (SQLite and Postgres), frontend tests, lint and build pass; the design system's rules (frontend/CLAUDE.md) hold. | none: covered by `pytest` (SQLite and Postgres 17), `yarn test:run` (the conventions tests included), `yarn lint`, `yarn build` |
