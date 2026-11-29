# QA plan: JSW-56 — Lead handover and recap: standing instructions, /jira-sdlc:handover and jsw recap on the lead's start line

What a browser shows of this issue is **Settings → Lead**: the standing instructions (a versioned field), each lead's
handover or "no handover" and what it started with, its recap opened in place, the question before a new lead whose
predecessor has no handover, and the start line shown wrapped. The line's quoting through a real shell, the recap's
filters, `jsw`, the late handover run and the fork's dedupe have no screen: the Coverage table names the tests that
cover them.

## Instance

- N: 111 (`instance.sh lookup --checkout <worktree>` in the worktree)
- URLs: frontend http://i111.localhost:23332 · api http://i111.localhost:23330 (the names `./stack status --instance 111`
  prints: `web app`, `API docs`)
- Start: `./stack start --instance 111` from the worktree root. It migrates the instance's database to
  `core.0040_lead_handover`, which seeds the instructions' version 1; `./stack restart api` alone doesn't.
- Login: the instance's UI-check staff user, `JSW_UI_CHECK_USER` / `JSW_UI_CHECK_PASSWORD` (set in the main checkout's
  `jira-sdlc-web/backend/.env.local`; the stack creates the user at every start). Sign in at
  http://i111.localhost:23332/login; take no screenshot while the password field is filled.

## Setup

From the worktree root. The first line loads the instance's own environment (its database): never print it. Everything
here writes the instance's own database only.

```bash
set -a; . ~/.local/state/jsw/i111/env; set +a
cd jira-sdlc-web/backend/server && PY="$PWD/../../venv/bin/python"
T=$(date +%H%M%S)   # this run's tag: its lead conversations are bound to qa-<T>-a and qa-<T>-b
QA_T="$T" "$PY" manage.py shell -c '
import os
from django.contrib.auth.models import User
from core import agents, lead_start
t = os.environ["QA_T"]
user = User.objects.filter(is_staff=True).order_by("pk").first()
a, code = agents.create_lead({}, user=user)
a, _ = agents.exchange(code, f"qa-{t}-a")
lead_start.write_handover(a, {"text": f"QA brief {t}: the user wants the button blue. Next: the header."}, by=agents.name_of(a))
b, code = agents.create_lead({}, user=user)
b, _ = agents.exchange(code, f"qa-{t}-b")   # a ends, handed over with its brief; b is live, with none
print(f"A={a.label} B={b.label}")' 2>/dev/null | tail -1
```

It prints `A=lead-<n> B=lead-<m>`: `<A>` and `<B>` below are those labels, and `<T>` the tag. If the instructions are not
at version 1 any more (an earlier run saved one), step 2's version numbers are one more each.

## Steps

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | open http://i111.localhost:23332/settings/lead | a section titled "Standing instructions", its line reads "Version 1, saved by docs/lead-instructions.md," followed by a date, and the field below holds text starting "- Drive the app through jsw first." | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/backend/server/core/lead_start.py`, `jira-sdlc-web/backend/server/core/migrations/0040_lead_handover.py` |
| 2 | at the end of the "Instructions" field, type a new line `- QA rule <T>: it's "quoted", $HOME stays` and click "Save a new version" | a message "Version 2 saved." appears, and the section's line reads "Version 2, saved by" followed by the UI-check user's name | screenshot, console | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/backend/server/core/agent_views.py` |
| 3 | look at the "The lead conversation" section | it names `<B>`; its "Instructions" row reads "v1 · v2 is current: it reads them again (jsw lead instructions)"; its "Handover" row reads "No handover" | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/backend/server/core/agents.py` |
| 4 | in the "Past lead conversations" table, find the row of `<A>` | its "Instructions" cell reads "v1" and its "Handover" cell starts "Written" | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx` |
| 5 | click "Open" in `<A>`'s "Handover" cell | a panel opens under the table with "Its handover", the line "Written by `<A>` for" …, and the text "QA brief `<T>`: the user wants the button blue. Next: the header." | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/backend/server/core/agents.py` |
| 6 | in that panel, click "Show its recap" | a text appears starting "# Recap: `<A>` for", with a "## Handover" heading and the brief's text under it | screenshot, network | `jira-sdlc-web/backend/server/core/recap.py`, `jira-sdlc-web/frontend/src/api/lead.ts` |
| 7 | click "Close" in the panel | the panel is gone | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx` |
| 8 | click "New lead conversation" (top of the page) | a dialog titled "`<B>` has no handover" opens; it says "`<B>` is live and hasn't written its handover yet."; a warning names "isn't synced on this station"; "Make the handover" is disabled and "Skip: start with the recap alone" is enabled | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/backend/server/core/lead_start.py` |
| 9 | click "Skip: start with the recap alone" | the dialog closes and a green panel "Start lead-…" shows the field "Run this in a terminal" holding a line that starts `claude --plugin-dir '`, contains `--append-system-prompt '- Drive the app`, contains `QA rule <T>: it'\''s "quoted", $HOME stays`, contains `/jira-sdlc:lead ` followed by the code, and then, on the next line, `# Recap: <B> for` | screenshot | `jira-sdlc-web/backend/server/core/lead_start.py`, `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx` |
| 10 | look at the field from step 9 | the line is wrapped over several lines inside the field (no horizontal scroll bar), and the recap's own lines start on lines of their own | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx` |
| 11 | click the copy button beside "Run this in a terminal" | "Copied." appears under the field | screenshot, console | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx` |

## Coverage

| Done when | Steps |
| -- | -- |
| Saving the instructions in Settings → Lead makes a new version (who, when); an agent's write is refused. | 1, 2; the refusal: `core/tests/test_lead_start.py::test_the_instructions_start_as_the_doc_and_each_save_is_a_version_only_the_user_makes` |
| A test pastes instructions with single and double quotes, $, backticks and newlines, and a recap with the same, through a real shell (bash -c of the built line with a stub claude), and the stub receives each argument byte for byte. | none: covered by `core/tests/test_lead_start.py::test_the_start_line_hands_the_instructions_and_the_recap_over_byte_for_byte`; step 9 shows the quoted line |
| The Lead view shows the line wrapped and copies it exact; each past lead shows its instructions version, its brief or "no handover", and its recap. | 3, 4, 5, 6, 9, 10, 11; the exact copy: `LeadTab.test.tsx` ("makes a new lead conversation …": the field's value is the line as built) |
| jsw recap answers for each filter from the app's read models with no model call, in JSON and Markdown; a lead's recap has the handover field, present or missing with its reason. | 6 (Markdown, present); the rest: `test_the_recap_gathers_a_leads_window_from_the_apps_records`, `test_the_recap_answers_each_filter_and_refuses_what_it_cant_read`, `jsw.test.sh` §11 |
| /jira-sdlc:handover in the live lead stores the brief on its row; from any other session the write is refused. | 5 (a stored brief shown); the write and refusals: `test_only_the_live_lead_writes_its_handover_and_each_write_is_a_version`, `jsw.test.sh` §11 |
| A new lead started with the built line shows its predecessor's recap, and reads it again from the app after login. | 9 (the recap on the line); the re-read is the lead skill's step 2 (`skills/lead/SKILL.md`), `test_a_new_lead_starts_with_its_predecessors_recap_and_keeps_it` |
| Making a lead after one with no handover offers make (with a cost) or skip; "make" runs the fork headless and stores its final message as that lead's brief; the old conversation's transcript is unchanged. | 8, 9; make and its cost: `test_a_late_handover_forks_the_leads_conversation_and_stores_its_final_message`, `LeadTab.test.tsx` ("asks for the predecessor's handover …") |
| A forked transcript's profile counts only its own turns (a test with a derived-from fixture). | none: covered by `test_a_forked_transcript_counts_only_its_own_turns` |
| whoami shows the instructions version, and the lead skill re-reads the text when it moved. | 3 (the moved version on the live lead); `test_whoami_says_the_version_a_lead_started_with_and_when_it_moved`, `skills/lead/SKILL.md` step 2 |
| The docs and the contract table above are updated in the same issue; jsw.test.sh, the web tests, yarn test:run && yarn lint && yarn build, and the plugin's checks pass. | none: the review and CI |
