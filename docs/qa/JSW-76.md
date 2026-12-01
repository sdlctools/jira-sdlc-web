# QA plan: JSW-76 — The epic in the app: links to the whole topic, its page with done and left, the Epics list, jsw epic verbs, a request's epic

## Instance

- N: the worktree's (`instance.sh lookup` in the worktree; 159 when this plan was written)
- URLs: frontend `http://i<N>.localhost:<frontend port>` · api `http://i<N>.localhost:<api port>` (`./stack status --instance <N>` prints both; 159: frontend `http://i159.localhost:23476`, api `http://i159.localhost:23474`)
- Start: `./stack start --instance <N>` from the workspace root; then `./stack restart api --instance <N>` once the
  migration `0048_epics` is applied (`manage.py migrate` with the instance's env, as Setup's shell runs)
- Login: the instance's UI-check staff user (`JSW_UI_CHECK_USER` in the main checkout's `jira-sdlc-web/backend/.env.local`; its password is `JSW_UI_CHECK_PASSWORD` there, never shown)

## Setup

1. From the worktree root, make a scratch project `qa-epic` in the instance's own database: an Epic `QAE-1` with a
   done task `QAE-2` and a story `QAE-3` (its feature `QAE-4`) under it, a second Epic `QAE-9` with nothing on it; an
   idea with one open question, a planned item whose issue is done, a new item and a cancelled job, all linked to
   `QAE-1`; and an item on no epic. The project has no Jira key and its checkout no `.jst/`, so nothing reaches Jira:

   ```bash
N=$(bash jira-sdlc-plugin/plugins/jira-sdlc/skills/_shared/scripts/posix/instance.sh lookup --checkout "$PWD" | sed -n 's/^instance=//p')
R="$HOME/.local/state/jsw/i$N/qa-epic/repo"; mkdir -p "$R"
git -C "$R" init -q -b development 2>/dev/null; git -C "$R" -c user.name=qa -c user.email=qa@localhost commit -q --allow-empty -m first
( set -a; . "$HOME/.local/state/jsw/i$N/env"; set +a; cd jira-sdlc-web/backend/server \
  && "$PWD/../../venv/bin/python" manage.py shell -c "
from core import backlog, epics, ideas
from core.models import BacklogItem, EpicLink, Idea, JiraIssue, Job, Project
p, _ = Project.objects.get_or_create(slug='qa-epic', defaults={'name': 'QA epic', 'repo_path': '$R'})
for key, summary, kind, parent, status, cat in (
        ('QAE-1', 'Asks and decisions', 'Epic', '', 'In Progress', 'indeterminate'),
        ('QAE-2', 'The ask card', 'Task', 'QAE-1', 'Done', 'done'),
        ('QAE-3', 'The decisions view', 'Story', 'QAE-1', 'In Progress', 'indeterminate'),
        ('QAE-4', 'Its page', 'Subtask', 'QAE-3', 'To Do', 'new'),
        ('QAE-9', 'צוותים', 'Epic', '', 'To Do', 'new')):
    JiraIssue.objects.update_or_create(key=key, defaults={'project': p, 'summary': summary, 'type': kind, 'status': status,
                                                          'status_category': cat, 'parent_key': parent})
EpicLink.objects.filter(project=p).delete()
Idea.objects.filter(project=p).delete(); BacklogItem.objects.filter(project=p).delete(); Job.objects.filter(project=p).delete()
idea = ideas.add(p, {'title': 'Decisions in one place'}, by='qa')
ideas.add_question(idea, text='Who closes a decision?', by='qa')
done_item = backlog.add(p, {'title': 'Show the ask card'}, by='qa')
BacklogItem.objects.filter(pk=done_item.pk).update(status='planned', issue_keys=['QAE-2'])
new_item = backlog.add(p, {'title': 'Count the decisions'}, by='qa')
free_item = backlog.add(p, {'title': 'Not on an epic yet'}, by='qa')
job = Job.objects.create(project=p, title='Review 02', drive='fresh', state='cancelled', by='qa')
for kind, target in (('idea', idea.pk), ('item', done_item.pk), ('item', new_item.pk), ('job', job.pk)):
    epics.link(p, 'QAE-1', kind, target, by='qa')
print('epic QAE-1 idea', idea.pk, 'items', done_item.pk, new_item.pk, free_item.pk, 'job', job.pk)" )
   ```

   It prints `epic QAE-1 idea <I> items <A> <B> <C> job <J>`: keep `<A>` (the planned item), `<C>` (the item on no
   epic). Running it again starts the data over.

## Steps

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | signed out, open `<frontend>/projects/qa-epic/epics` | the project's tabs show "Epics" selected; the table lists `QAE-1` "Asks and decisions" and `QAE-9` "צוותים" (right to left) | screenshot | `jira-sdlc-web/frontend/src/views/projects/EpicsTab.tsx`, `ProjectMain.tsx` |
| 2 | look at `QAE-1`'s row | its Done column reads 3 and its Left column 4; Issues 2, Linked 4; the "New epic" button is disabled | screenshot | `jira-sdlc-web/backend/server/core/epics.py` |
| 3 | click `QAE-1` | the page `/epics/QAE-1`: heading "Epic QAE-1", under it "Asks and decisions"; at its end the chips "In Progress" and "3 done, 4 left" | screenshot | `jira-sdlc-web/frontend/src/views/epics/EpicMain.tsx` |
| 4 | look at the box "As Jira holds it" | a warning: "Jira couldn't be read now: the rest of the page is the app's." (the scratch project has no Jira) | screenshot | `jira-sdlc-web/backend/server/core/epics.py` (`description`) |
| 5 | look at "Issues and stories" | "1 done, 1 left"; `QAE-2 The ask card` marked Done; `QAE-3 The decisions view` marked Left, with `QAE-4 Its page · To Do` under it | screenshot | `jira-sdlc-web/frontend/src/views/epics/EpicMain.tsx` |
| 6 | hover `QAE-3`'s link, then `QAE-2`'s | `QAE-3` goes to `/stories/QAE-3`, `QAE-2` to `/issues/QAE-2` | screenshot | `jira-sdlc-web/frontend/src/views/epics/EpicMain.tsx` |
| 7 | look at "Ideas" | "0 done, 1 left" and "Decisions: 0 done, 1 left"; the idea "Decisions in one place" with "Open questions (decisions left)" and "1. Who closes a decision?" | screenshot | `jira-sdlc-web/frontend/src/views/epics/EpicMain.tsx` |
| 8 | look at "Backlog items" and "Jobs" | items "1 done, 1 left": "Show the ask card" Done (Planned · QAE-2), "Count the decisions" Left (New); jobs "1 done, 0 left": "Review 02" Done, "Cancelled"; "Requests" and "Design notes and refs" read "Nothing here yet." | screenshot | `jira-sdlc-web/backend/server/core/epics.py` |
| 9 | no link form and no "Take … off the epic" button anywhere on the page | none shown signed out; the line "Sign in to make epics and link things to them." | screenshot | `jira-sdlc-web/frontend/src/views/epics/EpicMain.tsx` |
| 10 | sign in (header's Sign in), open `<frontend>/epics/QAE-1` | the form "Link to this epic" at the page's end: Kind "Idea", an empty text field, "Link" disabled | screenshot | `jira-sdlc-web/frontend/src/views/epics/EpicMain.tsx` |
| 11 | pick Kind "Ref", type `docs/design/epics.md`, click "Link" | "Design notes and refs" lists `docs/design/epics.md`; the field is empty again | screenshot, network | `jira-sdlc-web/backend/server/core/epic_views.py` |
| 12 | click the unlink icon beside `docs/design/epics.md` (its label "Take docs/design/epics.md off the epic") | "Design notes and refs" reads "Nothing here yet." again | screenshot | `jira-sdlc-web/frontend/src/views/epics/EpicMain.tsx` |
| 13 | Kind "Backlog item", type `<C>`, click "Link" | "Backlog items" now reads "1 done, 2 left" and lists "Not on an epic yet"; the header chip "3 done, 5 left" | screenshot | `jira-sdlc-web/backend/server/core/epics.py` (`link`) |
| 14 | click the idea "Decisions in one place" | the project's Ideas tab with the idea's panel open; in it "Epic: QAE-1 Asks and decisions", linking to `/epics/QAE-1` | screenshot | `jira-sdlc-web/frontend/src/views/shared/EpicField.tsx`, `views/projects/IdeaPanel.tsx` |
| 15 | open `<frontend>/projects/qa-epic/backlog?item=<A>` | the item's panel shows "Epic: QAE-1 Asks and decisions" and a field "Move it to another epic" | screenshot | `jira-sdlc-web/frontend/src/views/projects/BacklogItemPanel.tsx` |
| 16 | in "Move it to another epic" pick "QAE-9 צוותים", click "Move" | the panel shows "Epic: QAE-9 צוותים" | screenshot, network | `jira-sdlc-web/frontend/src/views/shared/EpicField.tsx` |
| 17 | click the unlink icon "Take it off QAE-9" | the panel shows "Epic: none" | screenshot | `jira-sdlc-web/frontend/src/views/shared/EpicField.tsx` |
| 18 | open `<frontend>/projects/qa-epic/epics`, click "New epic", type the summary `Jobs`, click "Make it in Jira" | the dialog stays, with "Not done" and "qa-epic has no Jira project" (nothing was sent to Jira) | screenshot, console | `jira-sdlc-web/frontend/src/views/projects/EpicsTab.tsx`, `backend/server/core/epics.py` (`create`) |
| 19 | switch the language to Hebrew (header), open `<frontend>/he/epics/QAE-1` | the page reads right to left: heading "אפיק QAE-1", the sections "נושאים וסיפורים", "רעיונות" | screenshot | `jira-sdlc-web/frontend/src/locales/he.ts` |

## Coverage

| Done when | Steps |
| -- | -- |
| 1. Epics list (a section or tab of the project): every Epic of the project from the read model, with counts done and left | 1, 2 |
| 2. The epic page /epics/<KEY>: the Jira epic (summary, status, description), then each kind in one place, each row with its state and a link to its own page; done and left per kind and for the epic | 3, 4, 5, 6, 7, 8; the description read live from Jira and every rule of done and left: none in a browser here (the scratch project has no Jira): covered by `core/tests/test_epics.py` (`test_the_epic_as_jira_holds_it_is_read_live_with_its_description`, `test_the_page_has_every_kind_with_its_progress_and_the_epics_done_and_left`, `test_a_request_is_done_planned_with_its_issues_done_or_failed_or_discarded`) |
| 3. Link and unlink on the epic page and from an idea, item, request or job's own page; a new Epic made from the app (jira.sh issue create --type Epic as the assigner), never a Django-only epic | 10, 11, 12, 13, 14, 15, 16, 17, 18; the Epic made in Jira: covered by `test_a_new_epic_is_made_in_jira_as_the_assigner_and_read_back` (a fake jira.sh) and the plugin's `jira` contract case `issue-create` |
| 4. Links flow down: an item promoted from an epic's idea, a request made of an epic's items, and the issues its assigner run creates are on that epic (the request passes "Epic: <KEY>" to the assigner) | none: no browser step makes them; covered by `test_an_epics_idea_promotes_into_its_items_and_their_request_takes_the_epic_to_the_assigner`, `test_items_on_two_epics_make_a_request_on_none_and_a_thing_on_an_epic_keeps_it` |
| 5. jsw epic list\|show\|add\|link\|unlink, with the lead's rights as for ideas and the backlog; events for every link change; a contract row where the plugin parses the app's answer | none: commands and API rights; covered by the plugin's `jsw.test.sh` (10c), `test_links_are_the_users_and_the_leads_never_a_managers_or_nobodys`, `test_a_link_and_an_unlink_are_events_…`, `core/tests/test_events_doc.py`, `test_contracts.py` |
| 6. docs/architecture.md: an Epics section and a decision row; AGENTS.md's backlog shapes add the epic field | none: docs; covered by review and `test_backlog.py` / `test_ideas.py`'s shape tests |
| 7. Last check, after landing, on the main app through the new verbs: the first epics, each with its in-flight Jira issues moved under it and its ideas, items, requests and jobs linked | none: after landing, on the main app (the story's acceptance), not in this instance |
