# QA plan: JSW-96 — The Issues list as a tree of epics, stories and issues, each opening its own page; an epic never opens as a work issue

## Instance

- N: the worktree's (`instance.sh lookup` in the worktree; 191 when this plan was written)
- URLs: frontend `http://i<N>.localhost:<frontend port>` · api `http://i<N>.localhost:<api port>` (`./stack status --instance <N>` prints both; 191: frontend `http://i191.localhost:23572`, api `http://i191.localhost:23570`)
- Start: `./stack start --instance <N>` from the workspace root; then `./stack restart api --instance <N>` so the API
  serves this branch's code (no migration)
- Login: none needed (every step reads, signed out)

## Setup

1. From the worktree root, make a scratch project `qa-tree` in the instance's own database: an Epic `QAT-1` "Jobs"
   holding a done task `QAT-2` "Job runs" and a story `QAT-3` "Job pages" (its feature `QAT-4` "The tree view"); a bug
   `QAT-5` "On its own" on no epic, and a Story `QAT-6` "A lone story" with no sub-tasks (an ordinary issue). The
   project has no Jira key and its checkout no `.jst/`, so nothing reaches Jira:

   ```bash
N=$(bash jira-sdlc-plugin/plugins/jira-sdlc/skills/_shared/scripts/posix/instance.sh lookup --checkout "$PWD" | sed -n 's/^instance=//p')
R="$HOME/.local/state/jsw/i$N/qa-tree/repo"; mkdir -p "$R"
git -C "$R" init -q -b development 2>/dev/null; git -C "$R" -c user.name=qa -c user.email=qa@localhost commit -q --allow-empty -m first
( set -a; . "$HOME/.local/state/jsw/i$N/env"; set +a; cd jira-sdlc-web/backend/server \
  && "$PWD/../../venv/bin/python" manage.py shell -c "
from core.models import JiraIssue, Project
p, _ = Project.objects.get_or_create(slug='qa-tree', defaults={'name': 'QA tree', 'repo_path': '$R'})
JiraIssue.objects.filter(project=p).delete()
for n, (key, summary, kind, parent, status) in enumerate((
        ('QAT-1', 'Jobs', 'Epic', '', 'In Progress'),
        ('QAT-2', 'Job runs', 'Task', 'QAT-1', 'Done'),
        ('QAT-3', 'Job pages', 'Story', 'QAT-1', 'In Progress'),
        ('QAT-4', 'The tree view', 'Subtask', 'QAT-3', 'To Do'),
        ('QAT-5', 'On its own', 'Bug', '', 'To Do'),
        ('QAT-6', 'A lone story', 'Story', '', 'Done'))):
    JiraIssue.objects.create(project=p, key=key, summary=summary, type=kind, parent_key=parent, status=status,
                             created=f'2099-01-01T1{n}:00:00.000+0000', updated=f'2099-01-01T1{n}:00:00.000+0000')
print('qa-tree', p.issues.count(), 'issues')" )
   ```

   It prints `qa-tree 6 issues`. Running it again starts the data over.

## Steps

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | open `<frontend>/issues`, pick the Project option ending "QA tree" | the count line reads "6 of N issues" (N the instance's total); the table's rows are `QAT-6`, `QAT-5`, `QAT-1`, in that order (newest first), and no other `QAT-` key | screenshot | `jira-sdlc-web/frontend/src/views/issues/IssuesMain.tsx`, `jira-sdlc-web/frontend/src/blocks/tables/IssuesTable/` |
| 2 | look at the Key column | each key has a small icon before it: `QAT-1` a purple bolt, `QAT-5` a red bug, `QAT-6` a green bookmark; `QAT-1` alone has a chevron button before its icon | screenshot | `jira-sdlc-web/frontend/src/blocks/status/IssueTypeIcon/` |
| 3 | click the chevron before `QAT-1` (its label "Show what QAT-1 holds") | two rows appear under `QAT-1`, set in: `QAT-3` "Job pages" (with its own chevron) then `QAT-2` "Job runs" | screenshot | `jira-sdlc-web/frontend/src/blocks/tables/IssuesTable/IssuesTable.tsx` |
| 4 | click the chevron before `QAT-3` | `QAT-4` "The tree view" appears under `QAT-3`, set in further | screenshot | `jira-sdlc-web/frontend/src/blocks/tables/IssuesTable/IssuesTable.tsx` |
| 5 | click the "Key" column header | the rows read `QAT-1`, `QAT-2`, `QAT-3`, `QAT-4`, `QAT-5`, `QAT-6`: each level sorted, children still under their parent | screenshot | `jira-sdlc-web/frontend/src/blocks/tables/IssuesTable/IssuesTable.tsx` |
| 6 | click the chevron before `QAT-1` again (label "Hide what QAT-1 holds") | only `QAT-1`, `QAT-5`, `QAT-6` remain | screenshot | `jira-sdlc-web/frontend/src/blocks/tables/IssuesTable/IssuesTable.tsx` |
| 7 | type `tree view` in "Search issues" | the rows are `QAT-1`, `QAT-3`, `QAT-4`, the first two open (chevrons pointing down); the count line reads "1 of N issues, and 2 more as a match's epic or story" | screenshot | `jira-sdlc-web/frontend/src/views/issues/issueTree.ts` |
| 8 | clear the search, turn on "Hide done" | `QAT-6` is gone; the count line reads "4 of N issues"; opening `QAT-1` shows `QAT-3` only (`QAT-2` is done) | screenshot | `jira-sdlc-web/frontend/src/views/issues/issueTree.ts` |
| 9 | turn "Hide done" off; open `QAT-1` and `QAT-3` where their chevron points sideways (a chevron pointing down is open already); hover each key in turn | `QAT-1` links to `/epics/QAT-1`, `QAT-3` to `/stories/QAT-3`, `QAT-2`, `QAT-4`, `QAT-5` and `QAT-6` to `/issues/<key>` | screenshot | `jira-sdlc-web/frontend/src/lib/workspace/issuePath.ts` |
| 10 | click `QAT-1` | the page `/epics/QAT-1`, heading "Epic QAT-1" (not the issue view) | screenshot | `jira-sdlc-web/frontend/src/views/epics/EpicMain.tsx` |
| 11 | open `<frontend>/issues/QAT-1/executor` directly | the address becomes `/epics/QAT-1`, heading "Epic QAT-1"; no stage strip (Planned … Done) and no "Approve the issue" button anywhere | screenshot | `jira-sdlc-web/frontend/src/views/issues/IssueMain.tsx` |
| 12 | open `<frontend>/issues/QAT-4` | the issue view of `QAT-4`; in its Overview the "Parent" field reads `QAT-3`, linking to `/stories/QAT-3` | screenshot | `jira-sdlc-web/frontend/src/views/issues/IssueMain.tsx`, `jira-sdlc-web/backend/server/core/issue_work.py` |
| 13 | open `<frontend>/issues/QAT-2` | its "Parent" field reads `QAT-1`, linking to `/epics/QAT-1` | screenshot, console | `jira-sdlc-web/frontend/src/views/issues/IssueMain.tsx` |
| 14 | open `<frontend>/epics/QAT-1` and hover `QAT-3`'s link, then `QAT-4`'s under it | `QAT-3` goes to `/stories/QAT-3`, `QAT-4` to `/issues/QAT-4` | screenshot | `jira-sdlc-web/frontend/src/views/epics/EpicMain.tsx` |
| 15 | open `<frontend>/projects/qa-tree/issues` and hover `QAT-1`, then `QAT-3` | `QAT-1` links to `/epics/QAT-1`, `QAT-3` to `/stories/QAT-3` | screenshot | `jira-sdlc-web/frontend/src/views/projects/ProjectMain.tsx` |
| 16 | switch the language to Hebrew (header), open `<frontend>/he/issues`, pick "QA tree", open `QAT-1` | the table reads right to left; the children sit set in from the right, under `QAT-1` | screenshot | `jira-sdlc-web/frontend/src/locales/he.ts` |

## Coverage

| Done when | Steps |
| -- | -- |
| 1. A click goes by kind: an Epic to /epics/:key, a story to /stories/:key, any other issue to /issues/:key. One helper decides this, and every issue link uses it: IssuesMain, ActiveMain (rowLink), IssueMain's parent field, EpicMain's child links, and the Overview/Project issue tables where they link | 9, 10, 12, 13, 14, 15; the Active page's rows (a story in flight needs a live worktree): covered by `issue.test.tsx` "opens a story's row on its story page" and `test_issue_work.py` (`kind` on the active rows); the Overview's table links to Jira only, unchanged; the helper by `lib/workspace/issuePath.test.ts` |
| 2. /issues/:key of an Epic redirects (replace) to /epics/:key; no epic shows the work stepper or offers Approve | 11; an Epic's approval refused by the API too: covered by `test_issue_review.py` `test_an_epic_is_never_approved` |
| 3. The Issues list is a tree: Epic and story rows are collapsible; children sit under their parent; type icon and key on every row; filters apply to the tree (a matching child keeps its parents visible) | 1, 2, 3, 4, 5, 6, 7, 8, 16 |
| 4. The count line stays truthful about what is shown | 1, 7, 8 |
