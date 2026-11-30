# QA plan: JSW-59 — A lead's start line carries the code and the brief, not the recap; the Lead view holds the line until the previous lead has a brief

What a browser shows of this issue is **Settings → Lead**: the gate before a new lead whose predecessor has no brief
(three ways on: wait for its own `/jira-sdlc:handover`, a late one, or start without it), the start line carrying the
brief (or the one line saying it was started without one) and never a recap, and the brief each lead started with.
The brief's budget, the API's 409, the migration, `whoami`'s `session.lead.brief`, `jsw lead brief` and the skills have
no screen: the Coverage table names the tests that cover them.

## Instance

- N: 213 (`instance.sh lookup --checkout <worktree>` in the worktree)
- URLs: frontend http://i213.localhost:23638 · api http://i213.localhost:23636 (the names `./stack status --instance 213`
  prints: `web app`, `API docs`)
- Start: `./stack start --instance 213` from the worktree root. It migrates the instance's database to
  `core.0042_lead_brief_on_the_line`; `./stack restart api` alone doesn't.
- Login: the instance's UI-check staff user, `JSW_UI_CHECK_USER` / `JSW_UI_CHECK_PASSWORD` (set in the main checkout's
  `jira-sdlc-web/backend/.env.local`; the stack creates the user at every start). Sign in at
  http://i213.localhost:23638/login; take no screenshot while the password field is filled.

## Setup

From the worktree root. The first line loads the instance's own environment (its database): never print it. Everything
here writes the instance's own database only.

```bash
set -a; . ~/.local/state/jsw/i213/env; set +a
cd jira-sdlc-web/backend/server && PY="$PWD/../../venv/bin/python"
T=$(date +%H%M%S)   # this run's tag: its lead conversations are bound to qa-<T>-a and qa-<T>-b
QA_T="$T" "$PY" manage.py shell -c '
import os
from django.contrib.auth.models import User
from core import agents, lead_start
t = os.environ["QA_T"]
user = User.objects.filter(is_staff=True).order_by("pk").first()
a, code = agents.create_lead({"without_brief": True}, user=user)
a, _ = agents.exchange(code, f"qa-{t}-a")
lead_start.write_handover(a, {"text": f"QA brief {t}: the user wants the button blue. Next: the header."}, by=agents.name_of(a))
b, code = agents.create_lead({}, user=user)   # a has a brief: no gate, and b starts with it
b, _ = agents.exchange(code, f"qa-{t}-b")     # a ends, handed over; b is live, with no brief of its own
print(f"A={a.label} B={b.label} BID={b.pk}")' 2>/dev/null | tail -1
```

It prints `A=lead-<n> B=lead-<m> BID=<id>`: `<A>`, `<B>` and `<BID>` below are those values, and `<T>` the tag. Keep the
shell open: step 8 runs one more command in it.

## Steps

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | open http://i213.localhost:23638/settings/lead | the "The lead conversation" section names `<B>`; its "Started with" row reads "`<A>`'s brief v1"; its "Handover" row reads "No handover" | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/backend/server/core/agents.py` |
| 2 | click "Open" in that section's "Handover" row | a panel opens with "What it started with", whose line reads "Instructions v" followed by a number, then "`<A>`'s brief v1, below."; under it a text box holds "QA brief `<T>`: the user wants the button blue. Next: the header." | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/backend/server/core/agents.py` |
| 3 | click "Close" in that panel, then "New lead conversation" (top of the page) | a dialog titled "`<B>` has no handover brief yet" opens; it says "A brief is at most 8,000 characters."; it has three headings, "Write it in its conversation", "Make it from its conversation" and "Start without it"; "Wait for its brief" is enabled; a warning names "isn't synced on this station" and "Make the handover" is disabled; "Start without `<B>`'s brief" is enabled | screenshot, console | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/backend/server/core/lead_start.py` |
| 4 | click "Start without `<B>`'s brief" | the dialog closes and a green panel "Start lead-…" shows the field "Run this in a terminal": its line contains `/jira-sdlc:lead ` followed by the code, then on the next line "The user chose to start without `<B>`'s handover brief: it has none. Its facts: `jsw recap --session <BID>`." It contains no "# Recap" | screenshot | `jira-sdlc-web/backend/server/core/lead_start.py`, `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx` |
| 5 | click "Done" under that field | the green panel is gone; the "The lead conversation" section still names `<B>` | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx` |
| 6 | click "New lead conversation" again | the same dialog, "`<B>` has no handover brief yet", opens again | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/backend/server/core/lead_start.py` |
| 7 | click "Wait for its brief" | a message in the dialog reads "Waiting for `<B>`'s brief: the new code is made as soon as it is written."; "Wait for its brief" is disabled; no green "Start lead-…" panel has appeared | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx` |
| 8 | leaving the page open, run in the Setup shell: `QA_B=<B> QA_T=<T> "$PY" manage.py shell -c 'import os; from core.models import AgentSession; from core import agents, lead_start; b = AgentSession.objects.get(label=os.environ["QA_B"], role="lead"); lead_start.write_handover(b, {"text": "B brief " + os.environ["QA_T"] + ": next, the footer."}, by=agents.name_of(b))' 2>/dev/null`, then wait up to 15 seconds on the page | the dialog closes by itself and a green panel "Start lead-…" appears; its line contains `/jira-sdlc:lead ` followed by the code, then on the next line "Handover brief of `<B>` (v1, written by the lead):", and after a blank line "B brief `<T>`: next, the footer." It contains no "# Recap" | screenshot, console | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/backend/server/core/lead_start.py`, `jira-sdlc-web/backend/server/core/agents.py` |
| 9 | click "Done", then "Open" in "The lead conversation" section's "Handover" row | the panel's "Its handover" shows "Written by `<B>` for" … and the text "B brief `<T>`: next, the footer."; "Show its recap" is still there, under "Its recap" | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx` |
| 10 | open http://i213.localhost:23636/api/v1/agent/lead/`<BID>`/brief/ | a JSON answer with `"version": 1`, `"text": "B brief <T>: next, the footer."`, `"budget": 8000` and a `versions` list of one; no `events` or `runs` field | screenshot, network | `jira-sdlc-web/backend/server/core/lead_start.py`, `jira-sdlc-web/backend/server/core/agent_views.py`, `jira-sdlc-web/backend/server/core/router.py` |

## Coverage

| Done when | Steps |
| -- | -- |
| 1. The start line carries the brief after the code, never in the system prompt; no recap and no "last message"; no predecessor → nothing after the code; started without a brief by choice → one line saying so, with `jsw recap --session <id>`. | 4, 8; the quoting and the system prompt: `core/tests/test_lead_start.py::test_the_start_line_hands_the_instructions_and_the_brief_over_byte_for_byte`, `test_a_new_lead_starts_with_its_predecessors_latest_brief_never_a_recap`; no predecessor: `test_agents.py::test_a_lead_conversation_is_made_in_the_lead_view_and_bound_to_its_conversation` |
| 2. skills/lead/SKILL.md names $ARGUMENTS at most once, measured (copies in the transcript, Claude Code version said in the skill). | none: the skill's comment (measured on 2.1.332: 2 copies with zero or one placeholder, 3 with two) and the review |
| 3. The brief has a budget enforced when it is written (400 naming it and the size); /jira-sdlc:handover states it; a late handover over it isn't stored and its run says why. | 3 (the budget shown); `test_a_brief_over_its_budget_is_refused_and_one_reads_the_brief_alone`, `test_a_late_handovers_final_message_over_the_budget_is_not_stored_and_its_run_says_why`; the run's reason in the view: `LeadTab.test.tsx` ("says why a late handover wrote no brief …") |
| 4. The gate: "New lead conversation" holds the line while the predecessor has no brief, with three ways on (its /jira-sdlc:handover, followed until the brief exists; a late one with its cost; start without, explicitly); POST agent/lead/ refuses (409) unless without_brief; the line is built from the latest brief version when shown. | 3, 4, 6, 7, 8; the 409 and the latest version: `test_no_code_while_the_predecessor_has_no_brief_unless_the_user_starts_without_it`, `test_a_new_lead_starts_with_its_predecessors_latest_brief_never_a_recap`; the late way: `LeadTab.test.tsx` ("makes a late handover …") |
| 5. The recap leaves the start (for_line, LINE_MAX, CUTS dropped); AgentSession keeps the predecessor and the brief version it started with, or that it started without one (a migration); whoami's session.lead reports that brief with moved. | 4, 8 (no recap on the line); the migration and whoami: `test_a_new_lead_starts_with_its_predecessors_latest_brief_never_a_recap`, `test_no_code_while_the_predecessor_has_no_brief_unless_the_user_starts_without_it` |
| 6. The lead skill re-reads the brief only when it moved and after a compaction, through a read of the brief alone (a jsw verb over a read-scope endpoint), said in §14 and jsw --help; the handover skill says the brief is what the next line carries, under the budget. | 10 (the endpoint); `jsw.test.sh` (`lead brief`), `test_a_brief_over_its_budget_is_refused_and_one_reads_the_brief_alone`; the skills: the review |
| 7. The Lead view's rows and opened panel show the brief a lead started with (version, or "started without a brief"); the recap stays reachable on demand; LeadTab.test.tsx covers the gate's three ways and the refusal. | 1, 2, 9; `LeadTab.test.tsx` (the gate's three ways, the refusal, "Started with") |
| 8. The workspace AGENTS.md contract rows and docs/agent-operations.md follow the change. | none: the review |
