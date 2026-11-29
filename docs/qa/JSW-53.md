# QA plan: JSW-53 — Ideas before the backlog: the Ideas tab and the Waiting on you page

Runs against the real API: JSW-52 (the ideas' models, API and `manage.py backlog idea`) is on this branch from
`development` (4b660b4), with its migration `core.0038_ideas`.

## Instance

- N: 218 (`instance.sh lookup --checkout <worktree>` in the worktree)
- URLs: frontend http://i218.localhost:23653 · api http://i218.localhost:23651 (the names `./stack status --instance 218` prints: `web app`, `API docs`)
- Start: `./stack start --instance 218` from the worktree root. The database must be at `core.0038_ideas`: an instance
  started before the merge isn't migrated by `./stack restart api`; run Setup's first two lines, then
  `"$PY" manage.py migrate core`, then `./stack restart api --instance 218`
- Login: the instance's UI-check staff user, `JSW_UI_CHECK_USER` / `JSW_UI_CHECK_PASSWORD` (set in the main checkout's
  `jira-sdlc-web/backend/.env.local`; the stack creates the user at every start). Sign in at
  http://i218.localhost:23653/login; take no screenshot while the password field is filled.

## Setup

From the worktree root. The first line loads the instance's own environment (its database): never print it.

```bash
set -a; . ~/.local/state/jsw/i218/env; set +a
cd jira-sdlc-web/backend/server && PY="$PWD/../../venv/bin/python"
T=$(date +%H%M%S)   # this run's tag: a rerun of Setup makes its own ideas, never a second "QA <T>" set
id_of() { python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])'; }
A=$("$PY" manage.py backlog idea add --project jira-sdlc-web --title "QA $T: teams of agents" --by qa --words "What if agents worked **in teams**?" | id_of)
B=$("$PY" manage.py backlog idea add --project jira-sdlc-web --title "QA $T: a brainstorm mode" --by qa | id_of)
C=$("$PY" manage.py backlog idea add --project jira-sdlc-web --title "QA $T: one to drop" --by qa | id_of)
"$PY" manage.py backlog idea edit "$A" --by qa --depends-on "$B" >/dev/null
"$PY" manage.py backlog idea status "$A" exploring --by qa >/dev/null
"$PY" manage.py backlog idea question add "$A" --text "Who holds the lead seat?" --suggestion "The *oldest* session." --by qa >/dev/null
"$PY" manage.py backlog idea question add "$A" --text "How many members?" --by qa >/dev/null
echo "T=$T A=$A B=$B C=$C"
```

1. It prints `T=<six digits> A=<n> B=<n> C=<n>`. Keep them: the steps write `<T>` for the tag (the ideas are titled "QA <T>: …"),
   step 15 needs `<B>`. Ideas from an earlier run stay in the list under their own tag; the steps search for this one's.
2. Sign in as the Login above. The header shows the user's name.

## Steps

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | open http://i218.localhost:23653/projects/jira-sdlc-web/ideas | the tab "Ideas" is selected (beside "Backlog"); tiles read "Seed", "Exploring", "Shaped", "Promoted", "Parked", "Dropped", each with a number | screenshot, console | `jira-sdlc-web/frontend/src/views/projects/IdeasTab.tsx`, `jira-sdlc-web/frontend/src/views/projects/ProjectMain.tsx` |
| 2 | type `QA <T>` in the "Search" field | the list shows exactly 3 rows: "QA <T>: teams of agents", "QA <T>: a brainstorm mode", "QA <T>: one to drop" | screenshot, network | `jira-sdlc-web/frontend/src/views/projects/IdeasTab.tsx`, `jira-sdlc-web/frontend/src/api/ideas.ts` |
| 3 | click the "Exploring" tile | the list shows "QA <T>: teams of agents" and not "QA <T>: a brainstorm mode"; click the tile again: both are back | screenshot | `jira-sdlc-web/frontend/src/views/projects/IdeasTab.tsx` |
| 4 | click the row "QA <T>: teams of agents" | a panel opens beside the list: title "QA <T>: teams of agents", a badge "Exploring", under "In your words" a quote "What if agents worked in teams?" ("in teams" in bold), under "Links" the line "Depends on: QA <T>: a brainstorm mode" | screenshot | `jira-sdlc-web/frontend/src/views/projects/IdeaPanel.tsx` |
| 5 | in the panel, click the tab "Questions (2 open)" | two cards: "Question 1" with "Who holds the lead seat?" and under "Suggested" "The oldest session." ("oldest" in italics), and "Question 2" with "How many members?"; each has a "Your answer" box and an "Answer" button, disabled while the box is empty | screenshot | `jira-sdlc-web/frontend/src/views/shared/IdeaQuestionCard.tsx` |
| 6 | in Question 2's "Your answer", type `Two at most.`, click its "Answer" | Question 2's badge reads "Answered", its text "Two at most." and "Answered by <the signed-in user>" with a date; the tab reads "Questions (1 open)" | screenshot, network | `jira-sdlc-web/frontend/src/views/shared/IdeaQuestionCard.tsx`, `jira-sdlc-web/frontend/src/views/projects/IdeaPanel.tsx` |
| 7 | open http://i218.localhost:23653/waiting | the heading "Waiting on you"; a section titled "QA <T>: teams of agents" (a link) with "Question 1" "Who holds the lead seat?"; no card "How many members?"; in the sidebar the entry "Waiting on you" is current and shows a number equal to the number of question cards on the page | screenshot, console | `jira-sdlc-web/frontend/src/views/ideas/WaitingMain.tsx`, `jira-sdlc-web/frontend/src/views/main/Sidebar.tsx`, `jira-sdlc-web/frontend/src/views/main/navCounts.ts` |
| 8 | in Question 1's "Your answer", type `The oldest session.`, click "Answer" | the card "Who holds the lead seat?" disappears; the sidebar's number drops by 1 (or the number disappears when it reaches 0) without a reload | screenshot, network | `jira-sdlc-web/frontend/src/views/ideas/WaitingMain.tsx`, `jira-sdlc-web/frontend/src/views/main/navCounts.ts` |
| 9 | click the sidebar's "Collapse navigation" (the « at its foot), then hover the Workspace icon | the Workspace icon carries a badge with the same number as before the collapse, if it was above 0; the tooltip reads "Workspace (<n> waiting)". Click « again to widen it | screenshot | `jira-sdlc-web/frontend/src/views/main/Sidebar.tsx` |
| 10 | open http://i218.localhost:23653/projects/jira-sdlc-web/ideas, type `QA <T>` in "Search", click the row "QA <T>: teams of agents", then click "Promote…" | a dialog "Promote into backlog items" with "Item 1": Title "QA <T>: teams of agents", What starting "What if agents worked **in teams**?"; its button reads "Promote into 1 item" | screenshot | `jira-sdlc-web/frontend/src/views/projects/IdeaPromoteDialog.tsx` |
| 11 | click "Add another item" | "Item 2" appears with an empty Title; the button "Promote into 2 items" is disabled | screenshot | `jira-sdlc-web/frontend/src/views/projects/IdeaPromoteDialog.tsx` |
| 12 | type `QA item two` in Item 2's Title, click "Promote into 2 items" | the dialog closes; the panel's badge reads "Promoted"; under "Promoted into" two links, "QA <T>: teams of agents" and "QA item two", each with a badge "New" | screenshot, network | `jira-sdlc-web/frontend/src/views/projects/IdeaPanel.tsx`, `jira-sdlc-web/frontend/src/views/projects/IdeaPromoteDialog.tsx` |
| 13 | click the link "QA item two" | the address is `/projects/jira-sdlc-web/backlog?item=<n>` and the Backlog tab's item panel shows "QA item two" | screenshot | `jira-sdlc-web/frontend/src/views/projects/IdeaPanel.tsx` |
| 14 | open http://i218.localhost:23653/projects/jira-sdlc-web/ideas, search `QA <T>`, click the row "QA <T>: a brainstorm mode", then click "Promote…" | the dialog "Promote into backlog items" is open; leave it open | screenshot | `jira-sdlc-web/frontend/src/views/projects/IdeaPromoteDialog.tsx` |
| 15 | in a shell, with Setup's first two lines run again: `"$PY" manage.py backlog idea status <B from Setup> dropped --by qa --reason "QA: dropped meanwhile"` | it prints the idea's JSON, `"status": "dropped"` | the command's output | none |
| 16 | in the open dialog, click "Promote into 1 item" | the dialog stays open and shows an alert titled "Not done" with the server's reason (English); behind it, the panel's badge reads "Dropped" | screenshot, network | `jira-sdlc-web/frontend/src/views/projects/IdeaPromoteDialog.tsx`, `jira-sdlc-web/frontend/src/views/projects/IdeaPanel.tsx` |
| 17 | click "Cancel"; in the list click the row "QA <T>: one to drop", click "Edit", in "Depends on" pick "#<A> QA <T>: teams of agents", click "Save" | under "Links", "Depends on: QA <T>: teams of agents"; then click the row "QA <T>: teams of agents": its "Links" also read "Depended on by: QA <T>: one to drop" | screenshot, network | `jira-sdlc-web/frontend/src/views/projects/IdeaDialog.tsx`, `jira-sdlc-web/frontend/src/views/projects/IdeaPanel.tsx` |
| 18 | click the row "QA <T>: one to drop", its "Questions" tab, "Add a question", type `Is it needed?` in "The question", click "Add" | a card "Question 1" "Is it needed?" with a badge "Open"; then click its "Withdraw…", type `QA` in "Why (optional)", click "Withdraw": its badge reads "Withdrawn" and "Withdrawn: QA" | screenshot, network | `jira-sdlc-web/frontend/src/views/projects/IdeaPanel.tsx`, `jira-sdlc-web/frontend/src/views/shared/IdeaQuestionCard.tsx` |
| 19 | click its "Details" tab, "Change the status…", pick "Dropped" in "To" | a field "Why it is dropped" appears and the button "Change" is disabled | screenshot | `jira-sdlc-web/frontend/src/views/projects/IdeaPanel.tsx` |
| 20 | type `QA: covered elsewhere` in "Why it is dropped", click "Change" | the panel's badge reads "Dropped" and a warning "Dropped" reads "QA: covered elsewhere"; "Promote…" is disabled | screenshot, network | `jira-sdlc-web/frontend/src/views/projects/IdeaPanel.tsx` |
| 21 | switch the language to Hebrew (the header's language switch) | the page is right to left; the tab reads "רעיונות"; the sidebar entry reads "ממתין לך" | screenshot | `jira-sdlc-web/frontend/src/locales/he.ts` |

## Coverage

| Done when | Steps |
| -- | -- |
| Component tests against mocked API answers of the contract (the list and its filter, the panel, each dialog, an answer, promote, the Waiting on you page and its count, a live event refreshing them, a refusal shown) | none: covered by `frontend/src/views/projects/ideas.test.tsx` and `frontend/src/views/ideas/waiting.test.tsx` (`yarn test:run`) |
| yarn test:run, yarn lint and yarn build green | none: covered by those commands in `jira-sdlc-web/frontend` |
| A browser check once issue 1 is merged: the tab | 1, 2, 3, 21 |
| … the panel | 4, 5, 17, 18, 19, 20 |
| … an answer | 6, 8 |
| … a promote | 10, 11, 12, 13, 16 |
| … the page and its count against the real API | 7, 8, 9 |
