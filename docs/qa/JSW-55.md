# QA plan: JSW-55 — Lead conversations: one lead, bound to its conversation, sharing the seat, with away mode as checkboxes

What a browser shows of this issue is **Settings → Lead** (the lead conversations and away mode) and what left
**Settings → Agents**. The binding, the shared seat, the refusals and `jsw` have no screen: the Coverage table names the
tests that cover them.

## Instance

- N: 150 (`instance.sh lookup --checkout <worktree>` in the worktree)
- URLs: frontend http://i150.localhost:23449 · api http://i150.localhost:23447 (the names `./stack status --instance 150` prints: `web app`, `API docs`)
- Start: `./stack start --instance 150` from the worktree root. It migrates the instance's database to
  `core.0039_lead_conversations`; `./stack restart api` alone doesn't.
- Login: the instance's UI-check staff user, `JSW_UI_CHECK_USER` / `JSW_UI_CHECK_PASSWORD` (set in the main checkout's
  `jira-sdlc-web/backend/.env.local`; the stack creates the user at every start). Sign in at
  http://i150.localhost:23449/login; take no screenshot while the password field is filled.

## Setup

From the worktree root. The first line loads the instance's own environment (its database): never print it. Everything
here writes the instance's own database only.

```bash
set -a; . ~/.local/state/jsw/i150/env; set +a
cd jira-sdlc-web/backend/server && PY="$PWD/../../venv/bin/python"
T=$(date +%H%M%S)   # this run's tag: its conversations are qa-<T>-a and qa-<T>-b
bind() {            # a lead conversation made and bound to conversation $1, as the Lead view and `jsw login` do; prints its label
  QA_CONV="$1" "$PY" manage.py shell -c '
import os
from django.contrib.auth.models import User
from core import agents
session, code = agents.create_lead({}, user=User.objects.filter(is_staff=True).order_by("pk").first())
session, _ = agents.exchange(code, os.environ["QA_CONV"])
print(session.label)' 2>/dev/null | tail -1
}
A=$(bind "qa-$T-a")
QA_CONV="qa-$T-a" "$PY" manage.py shell -c '
import os
from core.models import Conversation, ModelPrice, Project
ModelPrice.objects.update_or_create(model="qa-model", defaults=dict(input=1, cache_read=0, cache_write_5m=0, cache_write_1h=0, output=0))
Conversation.objects.create(project=Project.objects.get(slug="jira-sdlc-web"), provider="claude-code", session_id=os.environ["QA_CONV"],
    skill="jira-sdlc:lead", models_used=["qa-model"], tokens_in=2000000, tokens_out=0, tokens_cache_read=0, tokens_cache_write=0,
    first_ts="2026-01-01T00:00:00Z")' >/dev/null 2>&1
echo "T=$T A=$A"
```

1. It prints `T=<six digits> A=lead-<n>`. Keep them: the steps write `<T>` for the tag and `<A>` for that label. `<A>`
   is now the live lead conversation, bound to the conversation `qa-<T>-a`, with a synced transcript that cost $2.00.
   Lead conversations from an earlier run are in the "Past lead conversations" table; the steps name this run's.
2. Sign in as the Login above. The header shows the user's name, `ui-check`.

## Steps

Keep the shell of Setup open (its `bind`, `$PY` and `$T`): steps 6 and 11 run a command in it.

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | open http://i150.localhost:23449/settings/lead | the tabs read "Appearance", "Worker profiles", "Credential profiles", "Prices", "Agents", "Lead", "Stations", "QA", with "Lead" selected; a button "New lead conversation"; under the heading "The lead conversation" the name "<A> for admin" with a badge "Live" and a button "Revoke" | screenshot, console | `jira-sdlc-web/frontend/src/views/settings/SettingsMain.tsx`, `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx` |
| 2 | read the list under the name | "Conversation id" is `qa-<T>-a`; "Transcript" is a link "Open the conversation" with "$2.00" beside it; "Started" is a date and time; the line "It shares the seat with you. What it may do in your place is away mode's, below." | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/backend/server/core/agents.py` |
| 3 | scroll to the heading "Away mode" | the line "Off: the lead asks you."; a switch "Away mode", off; seven checkboxes, none ticked: "Merge an issue's PR by policy", "Move an issue to Done", "Wipe a landed issue's instance", "Approve an issue", "Answer runs' question cards as the lead", "Answer permission cards" (its caption starts "The riskiest"), and "Land a story into development", which is disabled (its caption: "Not yet: there is nothing to grant until stories exist."); the field "Until (optional)" is disabled; the button "Save away mode" is disabled; under them a line starting "Always yours, whatever is ticked:" | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/frontend/src/locales/en.ts` |
| 4 | click "New lead conversation". **Take no screenshot while the green box is shown**: its field holds a one-time start code | a green box titled "Start lead-<n> for ui-check" (a new number, not `<A>`); a field labelled "Run this in a terminal" whose value starts `claude "/jira-sdlc:lead ` and ends `"`; the text "Once it is started, that conversation is the lead and <A> ends: that is the handover. If you never run it, <A> stays the lead." | the box's title and that sentence, quoted (no screenshot) | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/backend/server/core/agent_views.py` |
| 5 | click "Done, hide it" | the green box is gone, and no start code is on the page; under the live lead a line "lead-<n>: its code isn't used yet (it works until <a time>). Until it is, nothing changes."; the live lead is still "<A> for admin" | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx` |
| 6 | in Setup's shell: `B=$(bind "qa-$T-b"); echo "B=$B"` | it prints `B=lead-<n>`, a label that is neither `<A>` nor step 4's. Keep it as `<B>` | the command's output | none |
| 7 | reload http://i150.localhost:23449/settings/lead | the live lead is "<B> for admin"; "Conversation id" is `qa-<T>-b`; "Transcript" reads "Not synced yet"; "Took over from" reads `<A>` | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/backend/server/core/agents.py` |
| 8 | scroll to the table "Past lead conversations" and find the row "<A> for admin" | under the name `qa-<T>-a`; "Started" and "Ended" are dates and times; "How it ended" reads "Handed over to <B>"; "Before and after" ends "before <B>"; "Transcript" is the link "Open the conversation" with "$2.00" | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/backend/server/core/agents.py` |
| 9 | under "Away mode": click the switch "Away mode", tick "Merge an issue's PR by policy" and "Answer permission cards", click "Save away mode" | a message "Away mode is on."; the line under the heading now starts "On, until you switch it off. Set by ui-check,"; the two boxes are ticked, the other five aren't; "Save away mode" is disabled again | screenshot, network | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/frontend/src/api/lead.ts`, `jira-sdlc-web/backend/server/core/agents.py` |
| 10 | reload the page and scroll to "Away mode" | the same: the line starts "On, until you switch it off.", the switch is on, "Merge an issue's PR by policy" and "Answer permission cards" are ticked | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/backend/server/core/agents.py` |
| 11 | in Setup's shell (it moves this away mode's end into the past): `"$PY" manage.py shell -c 'from datetime import timedelta; from django.utils import timezone; from core import agents; print(agents.AgentSession.objects.filter(pk=agents.live_lead().pk).update(away_until=timezone.now() - timedelta(minutes=5)))' 2>/dev/null \| tail -1` | it prints `1` | the command's output | none |
| 12 | reload the page and scroll to "Away mode" | the line starts "Ended by itself at" and ends ": every box is inert." (then "Set by ui-check, …"); the switch "Away mode" is off; "Merge an issue's PR by policy" and "Answer permission cards" are still ticked | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/backend/server/core/agents.py` |
| 13 | open http://i150.localhost:23449/settings/agents | the table has a row whose name reads "<B> for admin · the lead conversation" with "no expiry: until a handover or a revoke" under it; the page has no "The lead seat" line and no "Take the seat back" button | screenshot | `jira-sdlc-web/frontend/src/views/settings/AgentsTab.tsx` |
| 14 | click "New start code", then open the "Role" list in the dialog | exactly two options: "Manager" and "Station (a hub's read)"; no "Lead". Press Escape twice to close the list and the dialog | screenshot | `jira-sdlc-web/frontend/src/views/settings/AgentsTab.tsx` |
| 15 | open http://i150.localhost:23449/settings/lead and click "Revoke" beside the live lead | a dialog titled "Revoke <B>?" with the text "Its token is refused from now on, its away mode is switched off, and you plan alone until you make a new lead conversation." | screenshot | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx` |
| 16 | click "Revoke" in the dialog | a message "<B> revoked."; under "The lead conversation": "No lead conversation is live: you plan alone. Make one with "New lead conversation"."; under "Away mode": "Away mode is a live lead's: there is none.", the switch and every box disabled; the past table has a row "<B> for admin" whose "How it ended" reads "Revoked by ui-check" | screenshot, console | `jira-sdlc-web/frontend/src/views/settings/LeadTab.tsx`, `jira-sdlc-web/backend/server/core/agents.py` |

## Coverage

The criteria are the issue's, by its sections. `test_agents.py`, `test_ideas.py`, `test_issue_review.py` and `test_stations.py` are
`jira-sdlc-web/backend/server/core/tests/`; `LeadTab.test.tsx` and `AgentsTab.test.tsx` are
`jira-sdlc-web/frontend/src/views/settings/`; `jsw.test.sh` is
`jira-sdlc-plugin/plugins/jira-sdlc/skills/_shared/scripts/posix/jsw.test.sh`.

| Done when | Steps |
| -- | -- |
| Settings has a Lead view. "New lead conversation" shows a one-time code and the line `claude "/jira-sdlc:lead <code>"`, once. | 1, 4, 5 |
| Exchanging the code with a conversation id binds the lead to that conversation and revokes the previous live lead in the same transaction; the old conversation's token then gets a 401 that names the handover. A code that is never exchanged revokes nothing. | 5, 6, 7, 8 (what the view shows); the 401 and the transaction: none: covered by `test_agents.py` `test_binding_a_new_lead_hands_over_and_a_code_never_exchanged_ends_nothing` |
| A lead conversation has no expiry: it ends by a handover or a revoke. Managers and stations keep theirs. | 13, 16; the rest none: covered by `test_agents.py` `test_a_lead_conversation_is_made_in_the_lead_view_and_bound_to_its_conversation`, `test_creating_checks_role_scopes_lane_and_label` |
| The view lists the live lead and the past ones: started, ended, how it ended, the previous and the next lead, and its conversation (a link to the app's conversation page and its cost, null when the transcript isn't synced yet). | 1, 2, 7, 8, 16 |
| Events for a lead made, bound, handed over and revoked; never a code or a token in one. | none: covered by `test_agents.py` (the same two tests), `test_events_doc.py` |
| `jsw login --code C` sends `CLAUDE_CODE_SESSION_ID`; the app keeps it on the session and shows it in whoami and in the Lead view. | 2, 7 (the Lead view); the rest none: covered by `jsw.test.sh` section 2b, `test_agents.py` |
| jsw keeps the token in a file per app URL and conversation id (0600, in the 0700 folder), and sends the id on every call. | none: covered by `jsw.test.sh` sections 2, 2b |
| A call with the lead's token and another conversation id, or none, is refused with a reason that names the bound conversation. A headless run and another terminal session on the same machine therefore don't act as the lead. | none: covered by `test_agents.py` `test_the_leads_token_is_refused_from_another_conversation_or_from_none`, `jsw.test.sh` section 2b |
| `jsw logout` forgets only this conversation's token. The token file of the old layout is no longer read as this conversation's. | none: covered by `jsw.test.sh` section 2b |
| The `claude --resume` finding is written in the PR, in §14 and in the lead skill (what the user does after a resume). | none: a text check, the reviewer's (`jira-api-reference.md` §14, `skills/lead/SKILL.md`, the PR body) |
| With a live lead conversation: its ideas' writes, triage, requests (make, edit, discard, plan) and the assigner's question cards are allowed with no seat taken; the same actions by the staff session are allowed too. | none: covered by `test_agents.py` `test_the_lead_and_the_user_plan_together_with_no_seat_to_take`, `test_a_question_card_on_a_run_without_an_issue_is_planning_or_the_users`, `test_ideas.py` `test_plan_is_the_lead_conversations_and_every_staff_sessions_with_no_seat_to_take` |
| A second lead (another agent's token, a lead on another station) is refused plan, with the reason. | none: covered by `test_agents.py` `test_the_lead_and_the_user_plan_together_with_no_seat_to_take` |
| Every row and event these writes make names its author: the staff user, or the lead conversation's name. | none: covered by the same tests (`by` is `lead-1 for s` or `s`), and for the lead's approval, whose name the marker comment is read back with, `test_issue_review.py` `test_a_leads_approval_under_its_away_box_is_read_back_under_the_leads_name` |
| `core/actors.py`'s docstring and `refusal` say the new rule; the tests in `core/tests/test_agents.py` and the backlog's and ideas' tests cover both actors. | none: the tests themselves, and the reviewer's reading of the docstring |
| The Lead view has the switch, the boxes and "until <time>". Only a staff session changes them (settings); an agent is refused, the lead included. | 3, 9, 10; typing an end and sending it: none: covered by `LeadTab.test.tsx` "switches away mode on with its boxes and an end"; the refusal: `test_agents.py` `test_only_staff_set_away_mode_and_each_switch_is_an_event` |
| With away mode off, or past its "until", or with a box unticked, the lead is refused that action with a reason that names the box. With the box ticked it is allowed, and each use emits an event that names the grant. | 12 (an ended away mode, as shown); the refusals and the events: none: covered by `test_agents.py` `test_each_away_box_gates_its_action_and_names_itself`, `test_the_lead_uses_a_box_through_the_api_and_each_use_is_an_event`, `test_away_mode_ends_by_itself_at_its_until` |
| The boxes: merge by policy (the project's merge setting and `core.merge_policy`'s conditions still decide), Done, wipe, approve an issue, answer runs' question cards as the lead, answer permission cards. "Land a story into development" is part of the list's design but has nothing to gate until stories exist: not shown, or shown disabled, and said in the PR. | 3 |
| Never grantable, whatever the boxes say: away mode and its boxes, lead conversations and agent sessions, credentials, profiles, prices, onboarding and settings, the merge screen. | 3 (the "Always yours" line); none: covered by `test_agents.py` `test_each_away_box_gates_its_action_and_names_itself` |
| `GET agent/me/` (so `jsw whoami`) carries the away grant: on or off, each box, "until", and what is in force now. | none: covered by `test_agents.py` `test_only_staff_set_away_mode_and_each_switch_is_an_event`, `jsw.test.sh` section 2b |
| Events for away on, off, a box changed, the expiry, and each use (`docs/events.md`). | none: covered by `test_agents.py` (the three away tests), `test_events_doc.py` |
| `/jira-sdlc:lead <code>` logs in (`jsw login --code`), shows whoami with the away grant, the live state (`jsw status`) and what waits on the user (runs' open cards, ideas' open questions), and states the working rules. | none: a skill, not a screen; the executor's run report says how it was run against this instance |
| Without a code, or with a refused one, it says where the code comes from (the Lead view) and stops. | none: the same |
| It passes the plugin's checks (`claude plugin validate .`, `bash scripts/check-skill-size.sh`, the doc checks its AGENTS.md names for a new skill). | none: commands, in the executor's run report |
| The workspace AGENTS.md contract rows; `docs/agent-operations.md`; `jsw.sh --help`, `jira-api-reference.md` §14, `jsw.test.sh`; `jira-sdlc-web/docs/events.md`; the web app's AGENTS.md | none: docs, the reviewer's |
| Settings → Agents no longer makes a lead or shows a seat to take (the issue's "To settle": what becomes of `LeadSeat`, `POST agent/lead-seat/` and creating a lead role on Settings → Agents) | 13, 14 |
