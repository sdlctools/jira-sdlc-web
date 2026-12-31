# jira-sdlc-web: architecture (draft 1)

Status: draft, 2026-11-24. Nothing is built yet. This file records the decisions
made so far and the plan; open questions are at the end.

## 1. What it is

A local web control plane for every project managed with the
[jira-sdlc plugin](https://github.com/sdlctools/plugins): it shows the
projects' history (commits, Jira issues, assistant conversations), lets you
**start skill runs** (assigner, executor, reviewer) and **follow them live**,
answer them in a chat panel, and shows the whole feature flow, from playground
or issue to merged PR.

It replaces the GitHub Web Viewer spike
(`~/src/lectures/github-101/gh-viewer-backend-app/github-web-viewer`): same
views as a starting point, rewritten on a real backend instead of bash
pipelines.

## 2. Principles

1. **Jira and git are the system of record for the work.** Issue statuses,
   branches, worktrees and PRs are not modelled again. The plugin's skills move
   them; this app reads them (a synced read model) and launches the skills.
2. **Django/Postgres is the system of record for the app's own things**:
   registered projects, instances, runs, turns, conversations and usage,
   decisions, events.
3. **Dagster runs are steps, not lifecycles.** Long-lived things are rows with
   their own state; each action on them is one run. A skill run is minutes to
   hours, and its asks (a question, a permission) hold it while the human
   answers, up to `JSW_ASK_TIMEOUT_S` (an hour): skill runs have their own
   slots, so a wait holds only its own checkout (§6, *Pools*).
4. **The plugin holds the process logic.** Anything a skill also decides
   (which phase a feature is in, what the next action is) comes from the
   plugin's own scripts (`statuscheck.sh`, the story machine's `repos.sh next`), not from Python
   that could disagree with them. Agent work is always a plugin skill run; the
   web app supplies forms, gates, approvals and the live view.
5. **Secrets are write-only.** Onboarding writes
   `.jst/jira-sdlc-tools.local.env` from a form (file `0600`), or a machine-level
   credential profile (`~/.config/jira-sdlc/profiles/<name>.env`, `0600`, JSW-37);
   the app never reads either back, never shows a value, never logs one. What it
   needs to know (is a role's token set, does it authenticate, which source the
   scripts read) comes from statuscheck's rows.
6. **Local first, one staff user.** Every port binds to 127.0.0.1 (an instance
   to its own loopback name, `i<N>.localhost`); human actions need a Django
   session (CSRF included), as in ControlFreak. **The one exception is opt-in**
   (JSW-45, [stations.md](stations.md)): a machine that is a station sets
   `JSW_LAN_BIND` in its own `backend/.env.local`, and `./stack` runs a second
   listener of the main app's API (the same `runserver`, same port) on that LAN
   address; Dagster, the frontend, Postgres and every instance stay on loopback.
   **Off loopback, nothing is anonymous**: one middleware beside `core.actors`
   (`core/front_door.py`) asks every request whose `REMOTE_ADDR` (never a
   header) isn't loopback for a live bearer token or a staff session, on every
   URL (`status/*`, `admin/`, `api/schema/`, `api/docs/`, the plain views
   included), else a 401 `{"error": reason}`; only `POST agent/exchange/` and
   `POST auth/login/` (both throttled) stay open. From loopback the app behaves
   as before.
7. **One actor model** (JSW-41). A write's caller is a staff session or an
   agent session's bearer token (`core/agents.py`: a start code from Settings →
   Agents, single use and ten minutes, traded at `POST agent/exchange/`; only
   sha256s kept; or a link the user allows, below). Every write asks `core.actors.actor_allows(request, scope, issue)`: staff may do everything, and is never refused; an agent only its scopes
   (`read`, `run`, `answer` on an issue run's question cards, `sync`,
   `command`, `plan` for the lead conversation, which an assigner's
   question cards need too, `merge`), a manager only on its lane's issues
   (a run without an issue is never "any issue"), `done` and `wipe`
   only with the user's grant, and never an issue's approval, a permission
   card, the Merge button's landing (an agent merges by policy, JSW-44), the merge screen, grants or settings. `by`
   on every row and event is `actor_name(request)`: `manager-2 for admin`. A
   revoked or expired token is a 401 on any endpoint. A third role, **station**
   (JSW-45), is what a hub reads this station with: `read` only (JSW-100), no
   lane, never the lead, and `actors.refusal` refuses it every other scope
   whatever its row holds.
   **Signing in by a link** (`core/login_requests.py`, backlog 49): a session asks
   (`jsw login --request`, `POST agent/requests/`, from loopback only), the user
   opens `/allow/<id>`, compares its check code with the session's, and allows it with
   the rights asked for or fewer, or denies it; `jsw login --wait` then collects the
   token. The link names the request and opens nothing: the token goes once, to the
   secret `jsw` got when it asked (its sha256 kept) and to the conversation that asked.
   Only a staff session's own POST answers a request (never a GET, never an agent),
   and it can't give the lead's role, `plan`, `merge` or a station. A `LoginRequest`
   ends unanswered after ten minutes; five wait at most. Asking again in the same
   conversation ends its session before (`ended_how` `replaced`), whose runs stay its
   own. In a session's last half hour every answer carries `X-Jsw-Ends-In`.
   **The lead is one conversation** (JSW-55): made in Settings → Lead, started
   with `claude "/jira-sdlc:lead <code>"`, and bound to that Claude Code
   conversation's id (`jsw` sends it on every call as `X-Jsw-Conversation`; its
   token from another conversation, or from none, is a 401 that names the bound
   one). One is live at a time: binding a new one ends the previous (the
   handover); it has no expiry. It shares the seat with the user: its `plan`
   writes need nothing taken, and the user is never refused. **Away mode** is
   the user's grant to it, a switch and a box per action (merge by policy, Done,
   wipe, approve an issue, answer question cards, answer permission cards) with
   an optional end, kept on the lead's row and read there by `actors.refusal`
   on every check, shown by `GET agent/me/`, never taken from the lead's
   memory. With the user present the lead relays their own answer to a card
   (`relayed: true`).
8. **A flow step that matters is enforced by the app, not by an instruction.** A gate, a
   per-project setting re-checked each time, or a refusal with its reason; never a rule a
   skill or a session is told to follow, which gets skipped. A design that needs a step
   proposes the gate first; an instruction is a stopgap only, said so (as away mode's boxes
   replaced "the lead may do X while the user is away").

## 3. Lineage: what comes from where

**Copied from ControlFreak** (`~/projects/controlfreak`) once, then owned
here. Each copied file starts with `# copied from controlfreak@<sha>: <path>`.

| Area | What |
| -- | -- |
| Stack | `./stack` + `stack.d/` (stack contract v1), `ops/docker-compose.yml`, the settings split (`settings.py` / `settings_local.py` / `settings_pytest.py`), `.env.local` handling |
| Backend | DRF + drf-spectacular, Django session auth (and the app's own agent tokens, JSW-41), the `Event` outbox (`emit()` with the advisory lock) and long-poll `events/?after=&wait=` (since JSW-42 a documented contract, [events.md](events.md), woken by `LISTEN`/`NOTIFY` and streamed as server-sent events) |
| Execution | the `run_turn` op's `claude -p --output-format stream-json --verbose` argv and `--resume`, the growing-stream reader (`pipeline/limits.py`), the `instance_op` job (allow-listed env, scrubbed logs, URLs from the last line), the sweeps, later `permit_mcp.py` |
| Reading | `core/transcript.py` (`cf.transcript/1`: one entry list for a stream-json file or a Claude Code session), the `Conversation` / `TurnUsage` usage model |
| Frontend | start from `react-mui-app-boilerplate-2026`, then ControlFreak's blocks: `StateBadge`, `DataTable`, `TraceTimeline`, `ConversationView`, `EventsClient`, `CommitGraph`, the decision cards; the four tiers (base, patterns, blocks, screens) and their conventions tests |
| Onboarding | the shape of the Setup tab (§8), the survey document, the stack contract |

**Left in ControlFreak:** Space / Project / Plan / Task / Attempt / Turn as a
lifecycle, the manager and `cf`, clones, the merge and landing flows,
containment.

**From the GitHub Web Viewer, knowledge not code:** the dashboard and its
figures, the per-issue feature report, the conversation metrics (null is "not
measured", never 0), the snapshot data itself (§9).

## 4. Components

```
Browser (React, :8790) ── /api ──► Django + DRF (:8590) ──► Postgres (:53190)
     ▲  long-poll events,                │  rows: queued turns, instance ops
     │  tail run streams                 ▼
     │                          Dagster (:8690) daemon + sensors
     │                            ├── instance_op   up / restart / stop / down
     │                            ├── run_turn      claude -p … in an instance
     │                            └── sync_*        Jira, git, gh, conversations
     │                                   │
     └──────── data/runs/<run>/turn-N.jsonl (the stream is the truth)
```

## 5. Entities (first cut)

| Entity | Key fields | Notes |
| -- | -- | -- |
| `Project` | `slug`, `name`, `repo_path`, `jira_key`, `default_base_branch`, `production_branch`, `kind` (`single` / `submodules`), `members`, `color` | one jira-sdlc managed repo; config values come from its `.jst/jira-sdlc-tools.env`; the two branch fields are only a display copy of its `stack.d/STACK.md`'s `Branches: .` line (JSW-148: nothing that acts reads them, it reads the document, `core/stack_branches.py`) |
| `StatusCheck` | `project`, `status` (`queued` → `running` → `done` / `failed`), `results` (per role: exit code, rows, remedies), `plugin_sha` | one run of statuscheck for the three roles: the Setup tab's checklist (§8) |
| `SetupStep` | `project`, `step`, `state`, `version`, `last_run` | §8, from the survey on (slice 1 needs none: its checklist is statuscheck) |
| `Instance` | `project`, `kind` (`issue`; `job`, a job's dedicated environment, JSW-101; `playground`, a worktree with no issue, JSW-122), `worktree_path`, `branch`, `issue_key`, `n`, `state` as last seen (`running` / `stopped` / `absent` / `stale` / `no_stack` / `error`, [onboarding.md](onboarding.md) §6.2; `wiped` / `gone` once its worktree went, by the app's Wipe or outside it, with `retired_at`, `retired_by`), `owner`, `home`, the status report, `conflicts` (instance-number claims), `urls`, `repos.sh conflicts`' last answer (`merge_conflicts`, `merge_error`, `merge_checked_at`, JSW-32; its base rows' `sensitive` column names the conflicted files a human resolves, JSW-33), when it was found merged outside the app (`merged_outside_at`, JSW-44); its issue's phase, merged state and pause are the machine's (`MachineAnswer`), never kept here (JSW-93 deleted the `gate_*` copy of `repos.sh gate`'s answer) | a read model (slice 5a); the ops of 5b add what the app asked for. A wiped or gone row is kept, read-only, and never read again (JSW-26): one live row per worktree path beside any number of them. Promoting a playground fills `issue_key` and the branch |
| `InstanceOp` | `instance`, `action` (`start` / `stop` / `teardown` / `wipe`), `status`, `log_path`, `failed_step`, `urls`, `error` | one Dagster run per action (slice 5b) |
| `Run` | `project`, `kind` (`survey` / `stack` / `executor` / `assigner` / `reviewer` / `qa`, JSW-51; `task`, a version 2 job's agent, with its `attempt` and its answer, `structured_output`), `issue_key`, `issue_keys` (an assigner's), `checkout_path`, `instance` (nullable), `note` (the skill's arguments), `files` (a chat turn's pictures), `session_id` (chosen by us, `--session-id`), `status`, `revises`, `profile` (nullable) with the `model` and `effort` it recorded, `subagents_profile`, `subagents_model` and `subagents_effort` (a chat turn's: what the person fixed its subagents to; empty = the same as the chat), `report` and `prs` (its final result text and the PRs it lists, kept at its end, JSW-42), `activity` and `last_line_at` (what its stream last showed while it ran), `limit_window` and `limit_resets_at` (a usage-limit stop's), `not_before` and `limit_resume` (a resume waiting for the reset, JSW-47), `heads` (each repo's branch tip at a reviewer's, an executor's or a QA run's end), `qa` (what an executor run's end said about QA, JSW-51); a job's run (JSW-62, kinds `manager` / `agent`): `job`, `job_node` (a manager's step, an agent's node), `role` (the seat it took), `job_token_hash` (a manager's `JSW_TOKEN`), `lost_resume`, `disallowed_tools` (JSW-101: what its environment left out) | one skill invocation (slice 4's `SetupRun`, generalized in 6a); the session id makes the run ↔ conversation link exact; a follow-up turn is a run that `revises` it (`--resume`) |
| `PlaygroundAgent` | `instance`, `agent_session`, `lead` (its label then), `session_id`, `agent_id`, `description`, `asked` / `asked_at` / `asked_id` (the lead's message that led to it), `linked_by`, `created` | a lead's subagent linked to the playground it worked in; unique by session and id; its figures are read from its files, never kept |
| `StoredFile` | `sha256`, `name`, `type` (read from the bytes), `size`, `caption`, `created` | a file someone gave the app (backlog 917, `core/files.py`): the bytes are on disk, once per hash, under `<JSW_DATA_ROOT>/files/`; a row is one giving of them. What uses a file points at it (`Run.files`: a chat turn's pictures), so a new place is a new reference, never new storage |
| `WorkerProfile` | `name`, `model`, `effort`, `note`, `retired` | workspace-level worker profiles (JSW-20, §6 *Profiles*) |
| `Team` | `name`, a profile per role (`assigner`, `executor`, `reviewer`, `qa`, and `manager`, JSW-62: a job's manager runs' seat; null: the built-in default), `is_default` (at most one) | this station's teams (JSW-61, §6 *Teams*), Settings → Teams; a `BacklogRequest`'s `team`, a `Run`'s `team` (its name then, or `built-in`) |
| `Job` | `project`, `title`, `skill`, `args`, `drive` (`fresh` / `continue` / `terminal`), `environment` (`main` / `worktree` / `instance`, JSW-101), `tools` (its agents' extended boxes), `env` (a dedicated environment: an `Instance` of kind `job`), `state` (`planning` → `plan_ready` → `running` → `reporting` → `done`; `stopped`, `cancelled`), `team`, `by`, `driver` and `session_id`, `cwd` (a terminal job's conversation), `plan_proposed`, `plan` (as run), `plan_edits`, `plan_notes`, `plan_run_by` / `plan_run_at`, `report_path` / `report_copy` / `report_at`, `stop_reason` / `stopped_from` / `stop_run` | work for the system itself (JSW-62, §6 *Jobs*): a skill, its manager's steps and its agents, all `Run`s; the row is the job's whole state, which the step mover reads |
| `MachineJob`, `JobMachine`, `JobStep`, `JobBlock`, `JobTask`, `JobAttempt` | a job of version 2: `project`, `machine` (its files and what they say, kept once per content), `input`, `status` (`running` / `stuck` / `ended`), `state` (XState's own), `at`, `steps_taken`, `output`, `error`; its steps: an event, saved before it is taken, `number`, `outcome` (`waiting` → `taken` / `ignored` / `late`), the state after it; the blocks they started (`agent`, `agents`, `askUser`: `input`, `status` `working` → `ended` → `taken`, or `left`, `answer`); an agent's task (`role`, `model`, `effort`, `tools`, `task`, `answer`) and its attempts | §6 *Jobs, version 2*: driven by an XState machine; nothing of version 1's |
| `Landing` | `project`, `instance`, `issue_key`, `branch`, `status` (`paused` / `resumed` only on rows from before JSW-92), `steps`, `merged`, `review_run`, `tips`, `error`, `resumes`, `policy` (an agent's merge by policy: who, the setting, what was checked; JSW-44); its `repos.sh merge` calls get a `UserEntry` each (JSW-92 round 4: migration 0058 dropped round 3's `secret`) | merging an approved issue's PR(s) from the app, one landing at a time per project (JSW-21, §6 *Landing*) |
| `ToolRule` | `project`, `level` (`project` / `issue`), `issue_key`, `rule` (Claude Code's syntax), `allow` (false = a deny), `set_by`, `set_at`, `cleared_by`, `cleared_at`, `source_ask` | a tool a project's runs may use without asking, beyond the fixed ones (JSW-38, §6 *Allowed tools*); kept like a grant |
| `QaSetting` | one row: `enabled` (this station runs QA: Chrome with Claude in Chrome), `updated_by` | this station's QA (JSW-51, §6 *QA*), Settings → QA; its QA runs' profile is a team's (JSW-61) |
| `ModelPrice`, `CostSetting` | `model`, `input`, `cache_read`, `cache_write_5m`, `cache_write_1h`, `output` (per MTok), `updated_by`; one row: `window_k_usd` (K), `resume_short_max_tokens`, `resume_long_max_tokens` (the badge's session sizes) | the prices that make a run's tokens API-equivalent dollars, and K, dollars per 1% of the 5-hour window (JSW-38, §6 *Costs*) |
| `AgentSession`, `LeadSeat` | `label`, `role` (`lead` / `manager` / `station`), `lane` (issue keys), `scopes`, `user` (whom it acts for), `expires_at` (null: a lead conversation has none), `code_hash` / `code_expires_at` / `exchanged_at`, `token_hash`, a station's `renewed_at` / `old_token_hash` / `old_token_expires_at` (its token renews: [stations.md](stations.md)), `revoked_at` / `revoked_by` / `ended_how` (`revoked`, `handover`), `last_call_at` / `last_call`, `conversation_id` (the Claude Code conversation it is bound to, JSW-55), a lead's `previous`, its away grant (`away_on`, `away_boxes`, `away_until`, `away_set_by` / `away_set_at`) and what it started with (JSW-56: `instructions`; JSW-59: `brief_of` the predecessor, `start_brief` the brief version its line carried, `without_brief` when the user chose to start without one); one row: `session` (the live lead conversation; null = the user plans alone), `taken_by`, `taken_at` | a coding assistant's identity and what it may do (JSW-41, §2 principle 7); the lead conversation, which shares the seat with the user, and what the user lets it do while away (JSW-55) |
| `LeadInstructions` | `version` (1, 2, …), `text`, `by`, `created`; version 1 is `docs/lead-instructions.md` as it was | the user's standing instructions for the lead (JSW-56, `core/lead_start.py`): a field in Settings → Lead, each save a version; a lead's start line carries the current one, and the lead records it (`AgentSession.instructions`) |
| `LeadHandover` | `session` (the lead), `version`, `text`, `how` (`lead`: it wrote it; `late`: a `handover` run made it), `by`, `run`, `created` | a lead's handover brief (JSW-56): what only its conversation holds, written by `/jira-sdlc:handover`; the latest is the brief, and the next lead's start line carries it; as long as it needs to be, up to what one shell argument can carry (`ARGUMENT_MAX`, 100,000 bytes over the whole argument) |
| `LeadThread` | `text`, `waits_on` (`user`, `lead`, or what else in words), `ref` (an issue's key, `idea:N`, `item:N`, `run:N`, a pull request's or a page's address; or none), `by`, `created`, `closed_at` / `closed_by` / `ending`, `user_change` / `user_rev` (the user's last change the lead hasn't said it has read, and its number) | the lead's open threads (backlog 992, `core/lead_threads.py`): what was agreed or promised, isn't finished and no other record says. The seat's, so the next lead has them (`LeadSeat.threads_rev`: the number of the user's last change). Written by the live lead and the user, closed by them alone; "may be finished" is read from what it hangs on, never stored |
| `Station` | `name`, `kind` (`pc`; `cluster` and `service` listed, not offered), `url` (its entry point), `paired_at`, `session_label`, `token_expires_at`, `renewed_at`, `renew_error`, `about` (what its `station/` last said: its commits, its Dagster, its last update), `checked_at`, `last_seen_at`, `health`, `api_version` / `events_version`, `refusal`, `live_runs`; N1: `web_url`, `cursor`, `pulled_at`, `pull_error`, `pull_stopped`, `stale_since` | a station this hub reads (JSW-45, [stations.md](stations.md)); its token is in a `0600` file, never here |
| `StationEvent`, `StationRun` | `station`, `origin_id` (unique together); an event's `type`, `subject_type`/`subject_id`, `issue_key`, `project_slug`, `payload`, `created`; a run's `kind`, `issue_key`(`s`), `status`, `outcome`, `profile`, `model`, `cost_usd` / `own_cost_usd`, `report`, `prs`, `asks`, `waiting`, its times, `copied_at`, `project` (this hub's, if any) | a station's work, copied read only (JSW-46): written by `core/station_sync.py` alone, never edited elsewhere |
| `Grant` | `project`, `scope` (`resolve-conflicts`, `done`, `wipe`, `merge`, `qa`; A0's later scopes are more values), `level` (`project` / `issue`), `issue_key`, `allow` (false = a deny), `value` (`merge`'s policy, JSW-44; `qa`'s `reported` / `required`, JSW-51), `set_by`, `set_at`, `expires_at`, `cleared_by`, `cleared_at` | a standing answer to one of the app's own questions (JSW-33, §6 *Grants*); never edited or deleted: a cleared or expired one is kept, never read as granted |
| `Resolution` | `project`, `instance`, `issue_key`, `status` (`resolving` → `reviewing` → `approved` / `failed`; `abandoned`, JSW-34), `by` (`agent` / `hand`), `started_by`, `grant`, `conflict`, `sensitive`, `resolver_run`, `review_run`, `error`, `screen` (the merge screen's session: heads before, each repo's base and files, when pushed; JSW-34) | one way out of a merge-conflict pause and its review (JSW-33, §6 *The merge-conflict pause*) |
| `BacklogTag` | `project`, `name` (unique in it: lower case, hyphens for spaces), `by`, `created`; `BacklogItem.tags`, several per item | what a backlog item is about (backlog 1020, `core/backlog_tags.py`): one short list per project, staff's and the lead's to change (a rename, a merge and a removal reach every item), which whoever may add an item tags it from; a name the list hasn't is refused, with the closest one. The Backlog tab filters by them (all of the ones picked, `?tag=` in its address) and makes a request of the list shown. The items from before are tagged from a file the user looks through (`manage.py backlog tags suggest`, `apply`) |
| `BacklogItem`, `BacklogRequest` (+ `BacklogRequestItem`) | an item: `project`, `title`, `what`, `why`, `urgency`, `impact`, `source`, `by`, `user`, `run`, `added_kind` / `added_session` / `added_run` (who added it, from the token, JSW-100), `refs`, `status` (`new` → `triaged` → `in_request` → `planned`; `merged` / `rejected`), `merged_into`, `request`, `issue_keys`, `reject_reason`; a request: `project`, `title`, `text`, `status` (`draft` → `planning` → `planned` / `failed`; `discarded`), its items in order, `run`, `issue_keys`, `error`, `by` | the backlog (JSW-35, `core/backlog.py`): the app's own intake data, not a second Jira. An item ends at `planned` with its keys; those issues' status is read from `JiraIssue` on display, never stored. A request follows its whole plan, the first assigner run and each that went on from it (`go_on.plan`, JSW-177): its issues are those of all of them, a question or a usage limit keeps it `planning`, and one that failed is `planning` again, with its items, when its run goes on, and moves from `after_run`, a cancel, a broken run, or the liveness sweep for a run that ended unseen (never a read, JSW-68); a run that ended with its report moves it only once its keys are filtered to the issues it made (`Run.keys_kept_at`, `setup_runs.keep_made`), by `after_run` or, after a grace, by the sweep. Stop, on one that waits for a reply or for the usage limit (`can_stop`), closes the run (`Run.reply_closed`): nothing is queued after it. A request from a prompt (JSW-145, the project page's **New issue** tab, `POST projects/<slug>/backlog/requests/prompt/`, `backlog.plan_prompt`) holds only the user's text, no items: made and planned in one transaction, so a refusal leaves none, then moved by its run like any other |
| `Conversation`, `TurnUsage` | as in ControlFreak | also holds the imported history |
| `JiraIssue`, `StatusChange`, `Commit`, `Branch`, `Worktree`, `PullRequest` | read model | written only by the sync jobs |
| `MachineAnswer` | one issue's `repos.sh next` answer as last read (`kind`, `story`, `state`, `answer`, `exit_code`, `error`, `read_at`; `known`, `known_reason`: the last state read completely, which an unknown read never replaces, what a pause reads) | the story machine (JSW-92, `core/machine.py`): the one place the app learns an issue's kind, state and next action; a cache, read by the sync, never on a GET |
| `Story`, `StoryAction` | a story as `repos.sh story` last read it (`plan`, `plan_exit`, `plan_error`, `plan_read_at`: the names from when it held the deleted `repos.sh plan`'s answer); a step on it (`read`, `start`, `cut`, `advance`), run by Dagster | stories (JSW-73, `core/stories.py`, §6 *Stories*): the plan is a cache of the plugin's answer, as `MachineAnswer` is of `repos.sh next`'s, never a lifecycle; `JiraIssue.blocks` / `blocked_by` are the "depends on" edges (Jira's Blocks links), written by the Jira sync (an edge edited on the story page is the user's `relink`, run by the plugin); `UserEntry` (JSW-92): the app's confirmed entry to one of the user's commands, one per `repos.sh` call (`core/entries.py`) |
| `Event` | as in ControlFreak, plus `issue_key` (JSW-42) | the UI's live feed and the agents' data channel: a contract, [events.md](events.md) (types, subjects, payloads, `EVENTS_VERSION`), read by cursor, long-poll or stream; the screens follow it instead of polling (one `EventSource` per tab, `api/events.ts`) |

## 6. Runs

As built (slices 4 and 6a; [onboarding.md](onboarding.md) §6.1, §6.3):

- **Start**: a button queues a `Run`; the `setup_queue` sensor launches the
  `setup_run` job, which runs `claude -p` with `/jira-sdlc:<skill> <note>` on
  stdin in its checkout (the main checkout for the setup skills and the
  assigner, the issue's worktree for the executor), in its own process group,
  writing the stream to a file. Its environment is an allow-list.
- **Follow**: the UI tails that file by byte offset and renders it with the
  transcript parser, so a server restart or a closed tab loses nothing.
- **A convert run** (JSW-123, `core/convert.py`): a playground's Convert to issue, `/jira-sdlc:jira-task-assigner`
  with `mode=playground-to-issue` in the playground's worktree, holding it as an issue's runs do; its marker moves the
  playground's row to the issue it made (§7).
- **A handover run** (JSW-56): the Lead view's "Make the handover" for a lead
  with no brief queues a `handover` run, `claude -p --resume <its conversation> --fork-session` with `/jira-sdlc:handover mode=late`, where that
  conversation ran: read-only tools, no checkout held. Its final message is
  stored as the lead's brief (`LeadHandover`, `late`), unless it is too long
  for a start line to carry (not stored, never clipped; outcome `brief_too_long`); the old conversation
  stays as it was, and the profiler counts the fork's own turns only (its
  `derived-from … via: fork` row: the parent's message ids are skipped).
- **The recap** (JSW-56, `core/recap.py`, `GET recap/`, `jsw recap`): a window's
  events with their authors, runs, commits, PRs, Jira moves and a conversation's
  last turns, gathered by code (no model); a lead's carries its brief or why it
  is missing. On demand only (JSW-59): the next lead's start line carries its
  predecessor's brief, never a recap; the Lead view holds "New lead
  conversation" while that predecessor has no brief (its `/jira-sdlc:handover`,
  a late one, or starting without it, chosen explicitly: `without_brief`).
- **The open threads** (backlog 992, `core/lead_threads.py`, `jsw lead thread`, Settings → Lead): the lead writes one
  down when it is agreed or promised and closes it when it is done; the brief carries none, the next lead reads the
  list. What the user changes there is told to the live lead on every answer it gets (`X-Jsw-Threads-Changed`) until
  it confirms, by the change's number, that it has read it (`jsw lead thread read N…`): listing marks nothing, since an
  answer can be cut on its way. Until then its own edit, close and reopen of that thread are refused with the user's
  words, so neither writes over the other unknowingly.
- **Asks**: `AskUserQuestion` and any tool outside the skill's allowed ones
  reach the permit MCP (`core/permit_mcp.py`), and come up as question and
  permission cards; the run waits, its clock paused. This is how the
  assigner's plan confirmation and the reviewer's questions work headless.
- **Follow-up**: "Ask for changes" queues a run that `revises` the last one
  (`--resume`, the same session and checkout) with your note. An executor's or reviewer's run also offers
  **Start fresh**, a new run with the findings quoted as its note, beside a table of what each would cost (§6 *Costs*).
- **A run that stopped goes on** (JSW-177). One rule, `core/go_on.py`, says for every run whether its conversation goes on,
  from which run and how; the page, `jsw`, the queue and the start of a run that waited all ask it, and a run's JSON has
  its answer (`go_on`: `{from, how, refused}`, which `revisable` and `resumable` are worked out from). Its docstring holds
  the rule: what a run's line is, that runs which never had a conversation are passed over, and each refusal. **Continue**
  is the one way on after a cancel, a failure or a lost run: the same session, told when and by whom it was stopped, which
  subagents were cut off with it and what the person adds, which may be nothing (`core/run_again.py`). One that ended more than
  a day ago is asked about once on the page (`ended_long_ago`), never refused for it; after a usage limit
  it is Resume, below; a run that finished takes changes. A cancelled run counts as busy until its process has ended.
  Only the run's own process group is ended, known by its number and its start (`core/worker_proc.py`). What that doesn't
  reach is left alone and said on the page and to the session: a command that was detached lives on (an instance that a
  run started is one), and so does any background command when Claude Code has no time to end it. A planning run that goes on
  brings its failed backlog request back with its items, unless another request has one by then.
- **What lets a run in** is the same for a new one and for one that goes on (`setup_runs.queue_run`), decided under the
  project's lock and then the worktree's, whose row is read again there (a wipe, a landing and the merge screen are asked for
  under that one, so whichever comes second sees the other):

  | what is asked | of which kinds |
  | -- | -- |
  | the worktree is there and still what it was (not wiped, not converted, `go_on.no_place`) | every kind that works in one |
  | nothing holds it: a run, a wipe, the merge screen (a landing: one that goes on only) | every kind that works in one |
  | no op of the playground under way; no linked subagent at work, unless the person goes on anyway | Convert; Convert and a chat's turn |
  | the issue isn't paused by a merge conflict, but for that conflict's own review | reviewer; as it starts, again |
  | under "QA required", QA cleared the code as it is now | reviewer, but for a conflict's review; as it starts, again |
  | the code is still what that QA run had looked at: its verdict counts for the code at its end (`go_on`, so its page says it before a press) | a QA run that goes on; as it starts, again |
  | no other run of the main checkout | assigner, the Stack tab's steps |

  An approval is information, never a gate. Whether the base moved is the machine's to ask, at the merge.
- **A start that failed is asked for again** (JSW-177, `pipeline/setup.py` `next_start`): when Dagster's own record says that a
  skill run's start ended before it took the run, the sensor asks under the next key (`setup-run-7-2`, `-3`); after the third
  the run fails at once with Dagster's words. A run is taken once, under its lock, so a late start does nothing.
- **Its two limits** (`core/run_limits.py`, per project and kind, Setup → Workers → Run limits; a change counts at once).
  **Time** is one notice, never a stop: past its kind's minutes the heartbeat (`core/run_watch.py`) emits `run.over_time`,
  and once more only if the run goes quiet after; no worker gets a timeout. **Context** (900,000 tokens by default) is dealt
  with in one place, `core/context_limit.py`: the run is told of it at its start, and at the limit by a hook of its
  `--settings` (`core/context_hook.py`) after its next tool call; it finishes its step, commits, reports what is left and
  ends `failed` with `outcome` `context_limit`, an interruption. One that goes on is ended before its window is full. The
  next round is a fresh run started by the user or the lead with that report; a follow-up in a session with little room
  left says so before it starts. Claude Code's own compaction is off for every run, whatever the computer's settings say;
  whether it, or a hand-over of the app's own, should follow at the limit is undecided, and either goes in that module.
- **Activity, live, and the usage limit** (JSW-47, `core/run_activity.py`): each heartbeat reads what the run's
  `stream.jsonl` gained since the last and keeps on the row what it last showed (`Run.activity`: its last line's time,
  its last tool call as name + description, turns, context, cost so far; `last_line_at`), emitting `run.activity`
  when it changed. That event is hidden unless asked for (`include=activity`), so `jsw wait`'s `run.*` doesn't wake
  on every beat; the run panels and Active ask for it and patch it in. A running run with no line for
  `JSW_RUN_QUIET_MIN` (10) minutes shows "quiet for N min" (a card pending says "waiting on you" instead); liveness's
  "lost" stays the heartbeat's. A run whose result is the 429 after a `rejected` rate-limit event (Claude Code's own fields,
  never words) ends `failed` with `outcome` `limit_stopped`, its window and reset kept, and `run.limit_stopped`: never shown
  as a crash. Two heartbeats that see it end a process that lives on after it, for a background command (JSW-177). **Resume after
  the reset** queues a revision of the same session (`limit_resume`, a standard note): at once once the window reset,
  else with `not_before` the reset, which the sensor doesn't request earlier and liveness counts its queued time from
  (the liveness sweep releases it sooner once a later run made a request and ended without a limit stop: the window
  reopened, JSW-64, JSW-69);
  it holds the worktree while it waits, and Cancel cancels it; while a limit holds, one that waits for a later reset moves
  up to the reset that holds. A limit stop is an interruption, not a verdict: a
  resolution's resolver or review that stopped stays `resolving`/`reviewing` and its resume becomes its run; a backlog
  request's assigner that stopped keeps it `planning`; a landing whose reviewer stopped fails with "resume it after the
  reset, then merge again" (a landing doesn't wait hours).
- **Allowed tools** (JSW-38, `core/tool_rules.py`): every run has the fixed `--allowedTools` (Bash, Read, Grep, Glob,
  Write, Edit) and `--disallowedTools NotebookEdit`; any other call is a permission card. Two standing answers cut the
  cards down:
  - **Tool rules** (`Monitor`, `WebSearch`, `WebFetch(domain:…)`, `Skill(<name>)`), in Claude Code's own syntax,
    checked when set (a known tool, well formed; never a fixed tool alone, `NotebookEdit`, `AskUserQuestion` or
    `mcp__jsw__permit`), at the project level or an issue's (which wins for its rule either way), or for one run from
    its card. `queue_run` records the list on the run (`Run.allowed_tools`, with each rule's source) and passes it after
    the fixed ones. A WebFetch domain rule matches only an http(s) URL with no backslash, whitespace or control
    character: Claude Code reads URLs as WHATWG does and this app with Python's `urlparse`, and those disagree on
    `https://evil.example\@docs.djangoproject.com/`. The rules panel shows each rule's uses and the last one, read from
    each run's stream at its end (`Run.rule_uses`).
  - **Bash is exact and run-scoped** (the user's decision, 2026-11-28). A Bash card offers Allow once, Allow for this
    run (that exact command string, for the rest of the run and its revisions, then gone) and Deny. There are no
    project or issue Bash rules, no prefixes and no wildcards, because a prefix rule leaks: most commands run others
    given the right arguments (`git -c core.pager=…`, `npm run`, `sed e`, `tar --to-command`, `rsync -e`,
    `find -exec`), and the shell rewrites the first word before it runs it (`\bash`, `$SHELL`); every list of
    exceptions missed one. A run's Bash rule matches by string equality, on the server only, and is never passed to
    `--allowedTools` (Claude Code would read a `*` in it as a wildcard). `jsw` is no exception a project sets: a job's
    manager calls it as `bash <the plugin's absolute jsw.sh> …`, which the app allows by that path, on the server
    (`tool_rules.is_jsw_call`, `rule:own:jsw`, JSW-101; the old own-command prefix rule could never match it, and
    went). A Bash rule saved before the
    decision stays for the record, marked, and is in force nowhere: not in the app's check, and not in the
    `--allowedTools` a run starts with. **A build or test command** (`make`, `npm run`, `pytest`, a script such as
    `./stack`, an interpreter given a file) runs whatever code the run has written: allowing it for the run trusts the
    run's own code, and its card says so.
  - **The check** runs on the server, in `core.asks.file_ask`: a permission ask a rule a human set covers is recorded
    `allowed` with `decided_by` `rule:<run|project|issue>:<id>` and its `ask.answered` event, never a card, and the
    run's list says which rule allowed it, set by whom and when. `permit_mcp.py` is unchanged. A question is never
    matched, and refuses a run or project scope.
  - **A run reads its own saved output without a card** (backlog item 1062). When a command prints a lot, Claude Code saves
    the output under `~/.claude/projects/…/<session>/tool-results/`, and asks before the reads of it that it takes for an
    edit (a `sed` with a pattern; which ones changes with its version), which no setting lifts; so the app answers yes, on the server, to a command that is such a read and nothing else: one line
    that reads one file of the run's own conversation with `cat`, `head`, `tail`, `sed -n` (print only), `grep`, `cut` or
    `wc`, joined only by `|`. The whole list, how it is held and what it can't close are in `core/own_output.py`; it takes what
    is allowed, never what isn't forbidden, and a doubt or an error is a card. Each read is recorded `allowed` with
    `decided_by` `rule:own:output`, its event, and its line on the run. A wider list is the user's decision.
- **Pools**: one main-checkout run per project (a setup step or the assigner), one run per worktree (the executor or the reviewer);
  `queue_run` refuses a second one, and Dagster holds the same line (JSW-18, `pipeline/dagster.yaml`): each run's request is
  tagged `jsw/checkout` (its worktree, or the project's `repo_path`), one per value, and `jsw/kind=setup-run` caps them at
  10 on the machine. Instance ops are tagged `jsw/instance`, one per instance; landings `jsw/project`, one per project
  (JSW-21); the syncs and checks run one of a kind at a time. A queued row whose Dagster run the sensor still sees waiting isn't expired, however long the queue.
- **Lost work** (JSW-19, `core/liveness.py`): one rule for the five lifecycles Dagster runs (`Run`, `InstanceOp`,
  `StatusCheck`, `SetupAction`, and `Landing` since JSW-21). A queued row is lost once Dagster hasn't received or held its run for 10 min; a
  running one once it hasn't heartbeaten (every 10 s, through its subprocesses too) for 45 s; a run also once its
  process is gone and it hasn't beaten for 30 s. A lost row finishes `failed` with the reason and its `*.finished`
  event; a lost run's process group is killed first (only when its pid's command line still names the run's own
  MCP config), its asks expire. The queue functions apply it to their own scope, and the `liveness` job sweeps every
  project every minute, so a killed Dagster worker's run is failed within about two minutes with nothing new queued.
  Cancelling a run whose worker is gone kills it and finishes it at once. Dagster's own runs left `STARTED` by a stop
  (their worker killed with Dagster's process group) are failed by `./stack` just before it launches Dagster
  (`pipeline/dead_runs.py`, JSW-27), unless their worker still lives, so no one-at-a-time kind (the sweep itself)
  queues behind one for good; one whose worker died while Dagster runs, by its `dead_workers` sensor within 30 s: Dagster
  itself doesn't notice once the database was down (the thread that watches its workers ends at its first database error).
  **The database down for a while** (Docker restarted, backlog item 1147): silence counts only while it was up
  (`liveness.database_since`), so a run at work isn't lost when it comes back; a run that finished meanwhile, its worker dead
  because it could record nothing, isn't lost either: its stream holds its end, and the sweep ends it from there as its
  worker would have (`liveness.end_unseen`, `setup_runs.end_unwatched`), with its report, outcome and cost, `finished` when
  its stream last grew, `exit_code` null. Every request that fails for it is one 503 (`core/database_down.py`), which the
  page says above every screen while its reads wait (`frontend/src/api/databaseDown.ts`); Postgres comes back with Docker
  (`stack.d/README.md`). An api that starts while the database is down starts all the same (backlog item 1154:
  `core/management/commands/runserver.py`, for the LAN listener too): it says so in its log in one line, answers those
  503s, and works again within seconds of the database's return, with no restart. Django's own `runserver` checks the
  migrations before it listens, fails, and waits for a file to change; every other error at the start still stops it, a
  database that answers and refuses the app (a wrong password) among them. Restarting Dagster (`./stack restart dagster|all`, and so the workspace's `./stack update`)
  is refused while it would kill work (`pipeline/busy.py`, JSW-97, the one busy check): a Dagster run from `QUEUED`
  to `CANCELING` of any kind but the safe ones (the syncs, `liveness`, `statuscheck`, `station-sync`: redone by their
  schedule or sensor), or a row `liveness.live_work` names (a skill run, an op, a setup or story action, a landing,
  queued or running, and not lost already), less a Dagster run whose worker process is gone; unreadable reads as unknown and refuses too; `--force` restarts anyway. An instance's copied database has the main app's live work failed at its first start,
  "copied from the main database while live" (`liveness.fail_copied_live`, JSW-27), never found lost later.
  The worker never decides "lost" on its own (JSW-70): a heartbeat, `on_start` or `paused` callback that raises (the
  database restarting) is logged and the process carries on (`worker_proc.run_in_group`); only a falsy heartbeat (the
  row no longer runs) stops it, and the next beat reconnects a connection the error broke (`liveness.reconnect_if_broken`).
  A run's end phase beats between its reads of the stream, so a slow end isn't a gone process; its read back
  (`setup_runs.after_run`) logs a step that raises anything and still runs the rest (QA queued, resolution or backlog
  request moved on).
- **A read only reads** (JSW-68): a GET never moves state; it moves in the worker, the liveness sweep (each minute) or a
  sensor, so it doesn't change by who happens to look, race the sweep, or hide where it moves. Where each moves: a run's
  ask past its time expires on its worker's heartbeat step (`asks.paused`), else on the sweep (`asks.expire_due_in`);
  a planning backlog request whose run ended unseen, the resolutions and the jobs (of both versions) move on the sweep; an away grant past
  its end is switched off by the `liveness` job (`agents.expire_away`), and shown ended meanwhile (`agents.away`); an
  instances refresh asked for and never run is dropped by the sweep by the queued rows' rule (`liveness.refresh_lost`,
  `instances.refresh_lost`), not a timeout of its own. One write on every request stays: an agent token's `last_call`
  (`agents.session_for_token`), the call's own record, not a state; a job's take-over reads it (`jobs.TAKE_OVER_QUIET`).
- **Profiles** (JSW-20, `core/profiles.py`): a run is given a worker profile (a name for a model and an effort), never a
  model name. Profiles are workspace level (`WorkerProfile`, Settings → Worker profiles; seeded `opus-high`,
  `sonnet-high`, `fable-medium`, `fable-high`), never deleted, only retired (never while a team holds one). `queue_run`
  resolves the run's profile (a revision keeps its run's; else the one picked for it; else its team's, below) and
  records the model and effort it said then on the run, which `command()` passes as `--model` and `--effort`. The
  panels show the run's profile, its team and its cost, as API-equivalent (`total_cost_usd` of the stream's result).
- **Teams** (JSW-61, `core/teams.py`): which profiles a request's runs get, chosen once per request. A team is **this
  station's** (Settings → Teams): a name and a profile per role (assigner, executor, reviewer, QA; an unset role is the
  built-in default for it), because what a station can run depends on the subscription and models active on that
  machine; teams are never copied across stations. At most one is the station's **default**. With none, the **built-in
  default** applies: a model and an effort per role, not profile rows (assigner and executor `opus`/`high`, reviewer
  `sonnet`/`high`, QA `sonnet`). A request's team is chosen at **Plan it** (a dialog of the stations, each with its
  teams preset to its default; only this station can be ticked until N3) and stored on the `BacklogRequest`; it can be
  switched any time after planning (an event: who, when, from, to), which applies to runs not yet queued. Resolution
  for a run with no profile picked: the team of the request whose issues include the run's issue or its parent (an
  assigner run: the request it plans), else the station's default team, else the built-in default; the run records
  the team's name (`Run.team`, `built-in` for none), its payload carries it, and a hub's copy keeps it by name. A
  retired profile can't be put in a team, and retiring a profile a team holds is refused, naming the teams. The
  project role defaults (`ProjectProfile`) and the station's QA profile that came before were folded into one team per
  project by the migration (JSW-61); Setup → Workers names the station's default team.
- **Costs** (JSW-38, `core/run_costs.py`, `backlog/cache-resume-vs-fresh.md`): a run's end reads its stream once into
  `Run.usage` (the main session's requests once per message id: the model, the turns, the first and last request's
  usage, the session's size, each model's totals, the last request's time from the stream, else the run's end, which
  it says). Claude Code reports a resumed session's running total, so a revision shows its **own share** (its
  `cost_usd` less the revised run's; unknown when that is) beside the total, and **cache missed** when its first
  request read less than half the session from the cache. A finished executor or reviewer run with a session shows
  **resume or fresh**: the cache's countdown (the last request + 60 min, the 1-hour TTL), the session's size, each
  first request (warm: size × cache read; cold: size × 1-hour write) and turn, a fresh run's measured start (~32K
  written, ~15K read) and ~8 turns of rediscovery, and a badge (measured: warm and ≤ 200K → Resume, else Fresh with a
  hint; refined per §7 by a "depends on what the session knows" tick and a short/long choice). Its session sizes are
  staff settings beside K (`CostSetting`, 200K and 100K by default): today's sessions reach 340–480K. Prices per model are a
  staff-edited table (Settings → Prices; seeded for Opus 5.5, Sonnet 5.5, Fable 5.2); a model without one shows no
  estimate, never $0. K (dollars per 1% of the 5-hour window), when set, adds the share of the window. Everything is
  labelled API-equivalent: nothing bills or limits.
- **Review** (JSW-17): each issue an assigner run created (`Run.issue_keys`) has a screen,
  `/projects/<slug>/issues/<KEY>`, linked from the assigner's result and from its instance's row.
  It reads the issue live through `jira.sh` (`issue view`, `issue comment list`), the description
  converted from ADF to Markdown (`core/adf_markdown.py`: our own converter; a block Markdown can't
  hold stays a fenced `adf` block of its JSON, named on the screen), and staff edit the summary and
  description (`issue edit --summary / --adf-file`, only the fields that changed, refused with 409 if
  Jira changed them since the edit began) and approve it. **An approval is a Jira comment**
  (`Issue approved by <name> at <UTC>`, the name a staff user's or `lead-3 for admin` for the lead under its away box), read back from the comments; it gates nothing, and the
  executor and the reviewer run either way. Writes go as `JSW_REVIEW_ROLE` (the assigner), reads as
  `JSW_JIRA_ROLE`; each emits an event (`issue.edited`, `issue.approved`).
- **Landing** (JSW-21, `core/landing.py`): the app merges. Once an issue's latest reviewer run is approved (since JSW-87
  its outcome is its record, the `jsw/review` commit status on each head it ended on, read by `core/records.py`, never
  its report's text; the approval covers the heads that carry it), and no
  executor run in its worktree came after it (a refresh or a fix pushes code the approval didn't cover: re-run the
  reviewer), staff press **Merge** on its row (a story's features each land into the story's branch this way, and the story lands
  once, into its base, through its Land: the app's **Land into development**, or `user.sh land` headless): a `Landing` is queued, and the `landing` job runs a project's landings one at a time, in the
  order they were asked for (`jsw/project`), so the second never lands on a base its approval didn't see without
  waiting for the first. **The landing is the plugin's merge** (JSW-92): the `landing` job runs `repos.sh merge <KEY>`
  (`--land` for a story), the same merge, lander and order as the user's `user.sh merge` headless, through **the app's
  confirmed entry** (`core/entries.py`, the plugin's contract `user-entry`; the user's decision of 2026-12-08, "Same
  app-confirmed entry"): each merge call gets a new `UserEntry` (command `merge`, or `land` for a story; started by the
  user's Merge, or by policy), its id and secret handed to that call alone (`JSW_ENTRY`, `JSW_ENTRY_SECRET`, `JSW_URL`).
  Before reading anything repos.sh asks the app (`jsw.sh entry check` → `GET entries/<id>/confirm/?key=&command=`,
  `entries.confirm`) that the entry is that command's, for this issue, unused (the confirm uses it), and its landing
  still running (a merge by policy: the setting still allows it); a call carrying a session's or a run's token, or a
  Claude Code conversation, is refused, so an
  agent can't confirm one (D16: every merge traces to the user's decision in the app). Then merge reads the issue in
  full, merges only what a `jsw/review` success covers (each PR pinned to its head), the member PRs first, the lander,
  the landing PR last, under the landing lock (a story's QA hold refuses it, naming the story: item 250), and runs
  `advance` once the set has merged (ready for Done, a hold released and the next features cut at once). The app keeps
  only the queue, the grants and the **CI wait**: while merge stops with `ci=pending` (a field, never the error's words)
  the landing runs it again every `JSW_LANDING_CI_POLL_S`, up to `JSW_LANDING_CI_WAIT_S`. A required check that has no
  run at all on the head (merge's `unstarted=`) for `JSW_LANDING_CI_START_S` (five minutes) is told in the Landing tab
  once, with what to do, and is the landing's reason when it still hasn't started at the end (JSW-178). Which of the
  workspace's checks only the merge can turn green is the project's to declare (`JST_CI_AFTER_LAND`, the plugin's
  `project-config.md`): the members merge past them, and the workspace's PR merges last, once they are green on the
  lander's commit. **No answer from GitHub** (merge's exit 4: a read that wasn't complete, or no answer in time to a
  merge, a lock or a push; JSW-179) is no refusal: the same landing asks again after 15, 30, 60, 120 and 240 seconds
  (`JSW_LANDING_RETRY_S`), beating meanwhile, each time with a new entry and a step in the Landing tab that says why, when
  and which try (`again`), its time by the reader's clock (`next_at`) and, once the pause is over, that the try has begun
  (`begun`); a merge by policy asks its own read again the same way. An answered call starts the pauses anew.
  After the last one it ends with the reason and "(asked 6 times)". The plugin speaks of one call alone, and a read that failed
  can't see what an earlier call merged: so each such step, and each ending, says what the landing knows of all its calls
  (`_Progress.known`, `landing.outcome`): what merged, which merge was asked for and not answered, or that it merged nothing. Each call reads the approval, the checks and the
  setting anew and pins its merge to the head it read, so asking again merges nothing twice and nothing that moved. A
  merge whose answer didn't come (`unanswered=merge`) is looked up on GitHub after the next call and told as merged once
  (`landing.late_merges`), or as one that can't go through any more, once the head has moved from the commit asked for.
  **Whose a merge is** (JSW-179) is GitHub's own record's to say (`landing.merged_pr`: the commit that merged, who merged it, and
  this app's own account), never the end of a call: `gh pr merge` ends well on a pull request that has merged already, on any
  commit. So the plugin reads that record after every merge call, and says `merged=` only for the commit it asked for merged by
  its own account, else `other=`, whose it was. The app counts as its own what `merged=` names; an unanswered merge that GitHub
  shows on a commit asked for, since it asked, by this account (`landing.whose`; the commits are kept on the step); and, only
  when a merge call never said how it ended (killed, or its worker lost), what this account has merged since that call began.
  Every step says up to which call it has heard them out (`call`), so after a restart `lost_end` knows whether a call was still
  running: in a pause none was, and a merge by hand is somebody else's. Somebody else's merge is said with GitHub's name for who
  it was, is never in the landing's `merged`, gets no record of a policy's approval (a record names the approved commit of its
  own pull request alone; on the landing pull request that the lander opens later, those of the pull requests this landing
  merged itself, or none), and the landing goes on as after any member merged by hand. A landing is `done` only when the set has
  merged and some of it is its own: a set that others merged whole ends it `failed`, "this landing merged nothing: the set has
  merged without it", with who merged what. Where the app's account is also a person's own, only the commit and the time tell
  their merges apart;
  a lander's commit whose push got no answer (`unanswered=land`) is known as the landing's own by its next policy check;
  and a lock an earlier call left is taken over at once, by the name the landing hands the plugin (`JSW_HOLDER`,
  `landing.holder`). Anything else merge refuses
  (no approval on a head, a push since, a conflict) fails the landing with merge's reason: "not merged: …" while nothing
  merged, "partly merged: …" with which PRs merged and which are still open after some did. Once every PR of the set has
  merged it is `done`, whatever fails after it (told as a failed step: no new merge is needed). A landing whose worker was
  lost in its merge call reads the issue again before it says how it ended (`landing.lost_end`: `done` when the set has
  merged, else "lost: …" with which PRs merged), and a PR merged by hand before that call is named, never counted as the
  landing's (GitHub's `merged_at` against the call's start). **A landing never pauses**
  (the app's approval rules, its `land()` rounds over the deleted `repos.sh gate` and the landing pause are gone). The plugin's
  contract is `repos-merge`. The queue refuses only what is the app's (`landing.refusal`): the worktree gone or busy (a
  run, a wipe), a landing of it live, or merged since the worktree's latest run. Before a merge the row shows the
  machine's answer read now (`repos.sh next`), and per open PR its CI (its head commit's GitHub Actions runs and their
  jobs, `gh.sh api …/actions/runs?head_sha=`, and the repo's newest runs when that list leaves something open:
  `landing.head_runs`, the one way the plugin's machine reads them too, `contracts/gh.txt`, JSW-178; a fine-grained PAT
  can't read check runs, JSW-28; runs kept per workflow and event, newest by run number then attempt, item 162), which of
  its checks are judged once the members have merged, whether it changes `.jst/`, `stack`, `stack.d/` or
  `.github/workflows/`, and its size: information only. Once landed, each merged PR's base tip is recorded; another
  worktree whose branch doesn't contain the latest tip shows **behind**, with a refresh by an executor run. A queued
  landing can be cancelled; one that has started runs to its end. "Merged" is the machine's word: a `merged` read
  (`repos.sh next`, kept per issue, read for every tracked issue not merged yet by the instances' sync, and by the
  merge check, a landing and the conflict check) since the worktree's latest run means the PRs landed, through the app
  or by hand: no Merge is offered, and the issue isn't "approved, not merged yet".
- **A landed issue's instance stops by itself** (backlog item 181, `core/landed_stops.py`): one rule, asked as a landing's
  last step (once it has ended, so nothing here fails it) and at each read of the instances and of the machine after it
  (a merge by hand, on GitHub or from a terminal; a worktree that was busy when it landed). Only ever `./stack stop`: the
  data, the worktree and the branch stay, and a wipe stays a person's. Never a playground's, a job's or the main
  checkout's, nor a story's before its own landing; never while a run (QA, a chat's turn), a landing, an open merge
  screen or a linked subagent uses the worktree: the next read asks again. Once per landing: started again on purpose, it
  is kept. The op is the record (`requested_by` `app: landed`, the API's `reason` `landed`): its row on the Instances tab,
  the issue's overview and its Stack tab say why it stopped, or that it couldn't.
- **QA** (JSW-51, `core/qa.py`): a `qa` run is the plugin's `/jira-sdlc:jira-task-qa` run headless with Claude in
  Chrome (`--chrome`, its tools allowed, `Edit` disallowed), between the executor and the reviewer. An executor run
  that ends naming its QA plan (`QA plan: <path>`) queues one in its worktree when the project's QA setting (the `qa`
  grant beside the merge setting: off by default, `reported`, `required`; an issue overrides it) isn't off and this
  station runs QA (`QaSetting`, Settings → QA); `QA: none, because …`, no line, no browser on the station are kept on
  the executor's run and shown on the issue. One QA run at a time per station (Dagster's `jsw/browser` tag: one
  browser) and per worktree with the executor and the reviewer. Its marker is its outcome (`qa_passed`, `qa_failed`,
  `qa_incomplete`, `qa_not_needed`), its end keeps the heads it checked, its evidence is its run's `qa/` folder (the run
  panel shows the report, the screenshots, the GIF and the console and network errors, served path-checked, images and
  text only). The reviewer's note carries `qa-report=<path>` when a report covers the head it reviews; under "QA
  required" a reviewer run, and an agent's merge, wait for a pass (or `QA: none`) on those heads. The human's Merge
  isn't held. The contract's lines are in the workspace `AGENTS.md`.
- **Merge by policy** (JSW-44, `core/merge_policy.py`): an agent with the `merge` scope asks `POST issues/<KEY>/merge/`
  (`jsw merge`). The project's setting, on the Setup tab beside the grants, is the `merge` grant with a value: **You
  merge** (the default: no grant, or a deny), **Agents, when approved and checks are green** (`approved-green`), or
  **Agents, when approved** (`approved`, a project without CI); an issue's setting overrides it either way. Into the
  production branch it is always the human: not a setting. The app checks, and refuses naming the first that fails:
  the setting, the landing's own conditions (`landing.refusal`), the machine read now (`repos.sh next`: a state that
  merges, else its reason), each open PR's base (the base branch or the issue's parent branch, never production), and
  with `approved-green` each open PR's CI as the machine reads its declared gate (`ci` green; the workspace's own PR
  may read `after-land` while a member's is open, and the record names the check judged later, JSW-178). Then it queues the Merge
  button's landing, with what was checked as `Landing.policy`: the `landing.queued` event and a comment on each PR it
  merges say who and what ("merged by manager-2 for admin under agents when approved and green: APPROVED at `cd09f85`,
  CI green on 1 PR"). When it runs, the setting is read again and the bases from a fresh machine read, and the app's
  confirm reads the setting once more. The human's Merge isn't held by it. A staff session's call queues the Merge
  button's landing,
  under no setting. **Only `repos.sh merge` merges** (user.sh's, or the landing queue's through its entry): it runs
  `gh.sh pr merge` with `JSW_LANDING` set, and the plugin's `gh.sh` refuses `pr merge` without it (exit 5, "merges go through the app (jsw merge)"), so a
  run's own merge is refused; the threat model is mistakes, not a hostile agent. When the machine
  (`repos.sh next`, `machine.read_next`) starts reading `merged` for an issue no landing merged (none running or done,
  none that merged a PR), its live instance keeps `merged_outside_at` and an `instance.merged_outside` event is
  emitted: the merge panel's card **Merged outside the app**, until the machine reads another complete state.
- **The merge-conflict pause** (JSW-32, `core/conflicts.py`; part A of three, B and C add the agent's resolution and a
  three-way merge screen): a merge conflict is a state of the issue's flow that pauses it, and the plugin decides it.
  `repos.sh conflicts` dry-runs each live issue branch's merge (`git merge-tree`, no GitHub API) with its base and
  with the project's other live issue branches; it runs after every landing (for the other worktrees: the base moved),
  in the instance sync, and on the card's **Refresh**, and its rows are kept on the instance. Where a branch conflicts
  with its base, or the issue is paused already, the app reads the story machine (`repos.sh next`), whose
  `state=conflict` *is* the pause (kept on the issue's `MachineAnswer`, its `known` state; JSW-93: `repos.sh gate`'s
  `phase=conflict` before): the issue view, `/active` (waiting on you) and the Instances tab show
  **Paused: merge conflict** with the machine's reason and the files, and the way out by hand (merge the base in the
  worktree, resolve, push, Refresh). While it reads `conflict`, nothing starts a review, a landing or a Merge: Merge
  is refused (`landing.refusal`, which `queue_landing`, a queued landing's start and the merge check share), a
  landing's `repos.sh merge` refuses it itself, and every reviewer run is refused where they all
  meet (`setup_runs.queue_run`: from the issue, a revision, the landing's own), and one queued before the pause fails
  when it starts (`run_setup`). Executor runs aren't: they are the
  way out. Two open branches that conflict with each other are a warning on both ("conflicts with JSW-29 in
  `stack`"), never a pause: neither base has moved yet. Member pointers two landings both moved are no pause either:
  the plugin's landing merges the base in itself. A hand merge on GitHub can't be stopped from here; use one landing
  path per issue (the app's Merge, or GitHub alone). A machine read that couldn't read the state (`state=unknown`, exit 4:
  a failed fetch) never replaces a remembered `conflict` (JSW-33; `MachineAnswer.known`): the card stays.
- **The way out of the pause** (JSW-33, `core/resolutions.py`): the pause asks a question, **Resolve it myself**
  (the three-way merge screen, below; or, outside the app, in the worktree, then Refresh) or **Let the agent resolve it** (the executor
  in resolve mode: its note's first line `mode=resolve-conflicts`, the plugin's
  `skills/_shared/resolve-conflicts.md`; its last line `CONFLICT RESOLVED <repo>@<sha>…` or
  `CONFLICT NOT RESOLVED: <reason>` is the run's outcome, `resolved` / `not_resolved`). **"…and for the rest of this
  issue"** also sets the issue's grant. A grant that allows it (below) starts the resolver the moment the machine starts
  reading `conflict` (`machine.read_next`, `resolutions.paused_now`), with no question, and the card says which grant
  did; a file the plugin marks sensitive (the `sensitive` column of `repos.sh conflicts`' base rows, as the deleted
  gate's `sensitive=` was: `.jst/`, `stack`, `stack.d/`, CI workflows, migrations, the recipes aside) always asks, and a
  human who chooses the agent for it says so to the resolver (`sensitive=yes`). A grant decides on those rows read
  again at that moment (`landing.fresh_sensitive`), never on the ones the last conflict check kept, which can predate
  the conflict; a read that fails, or finds no base conflict while the machine reads one, asks too (JSW-93). Each attempt is a `Resolution`. When
  the resolver ends resolved and the machine no longer reads `conflict`, or when the machine's `known` state moves out
  of it into one that reviews or merges with no resolver running (a merge pushed by hand; `resolutions.lifted`), the
  **resolution review** runs: a fresh reviewer run (its note's first
  line `mode=resolution-review`, with the conflict quoted; the plugin's `skills/_shared/resolution-review.md`), the
  one review the pause lets start. The pause stays truly blocking until it approves: `landing.paused` reads the latest
  resolution too, so Merge, a landing round and every other reviewer run are refused while one is `resolving` or
  `reviewing`, and after one `failed` (a resolver that didn't resolve, a review that wasn't APPROVED), with that
  reason, until a new resolution or "Review the resolution again" approves. Then Merge comes back: no landing waits on
  it (since JSW-92 a landing never pauses; `repos.sh merge` refuses a conflict and the landing fails with that reason,
  and the 0057 migration cancelled the landings left `paused`), and Resolution rows record the attempts. Merge
  simply comes back. A review that couldn't start (the worktree busy) and a resolution whose run was lost are moved on
  by `resolutions.advance` (after every worktree run, and on the liveness sweep's minute; JSW-68: no longer in the instance
  sync).
- **The three-way merge screen** (JSW-34, `core/merge_screen.py`, `/projects/<slug>/instances/<id>/merge`):
  "Resolve it myself" on the card. **Start the merge** merges the base in the issue's worktree the executor's way,
  only in the repos whose conflict rows name a base conflict: `repos.sh sync` for members (it commits the clean ones
  and stops at the first conflict, in that member's own git directory), `git merge --no-ff --no-commit origin/<base>` in the root. It is a `Resolution` (`by=hand`, its `screen` set) that stays `resolving` while the user
  works, and holds the worktree: no worktree run (`setup_runs.queue_run`), agent resolution, landing, Merge
  (`landing.paused` says who is resolving it) or wipe starts meanwhile, and `advance` never takes it for a lost run.
  Per conflicted file the screen shows git's stages (`:1:` base, `:2:` ours, `:3:` theirs, from `git ls-files -u` and
  `git cat-file`; once staged, from the merge's own commits) and the worktree's file as the result, with git's markers.
  The hunks are read from those markers in the browser: take ours, theirs or both, by button or key (Alt+↓/↑ hunks,
  Ctrl+Alt+1/2/3 the takes (not Alt+1/2/3: Chrome and Firefox switch tabs with it on Linux), Alt+PageDown/PageUp
  files, Ctrl+S save the file), and the code stays left to right on a
  Hebrew page. Saving a file writes it and stages it (`git add`); one with a marker left is refused. A binary file, a
  member pointer, a symlink, a file deleted on one side or one over 512 KB isn't shown: the screen says so, gives the
  repo's folder in the worktree and, to copy, the command per sensible choice (`cd <repo> && git …`, its paths
  shell-quoted: a binary, too-large or symlink file keeps ours or theirs, `git checkout --ours|--theirs` then `git add`;
  a file deleted on one side is kept, `git add`, or deleted, `git rm`; a member pointer takes ours's or theirs's,
  `git update-index --cacheinfo 160000 <sha> <path>`, its member's checkout untouched). git's own reading (unmerged or
  not) is what counts: the screen's Refresh reads it again. The screen itself follows its instance's events and its
  issue's `resolution.*` (JSW-67): a session started, pushed or abandoned elsewhere shows here, the files' drafts kept.
  **Save the merge and push** commits each
  repo's merge (members first; its message names the user and the screen, says per file what was kept (ours, theirs,
  or an edit) for the resolution review, and carries no `Conflict-Resolved:`
  trailer, so `repos.sh resolutions` reads it as `by=hand`), runs `sync` again while a member conflicted (the next
  member may conflict: the screen shows it), then `repos.sh push` (members first, the root last), then reads the machine
  (`repos.sh next`). The app never un-pauses on its own reading: once the machine stops reading `conflict`,
  `resolutions.lifted` turns the session into its resolution review, and the flow resumes as above. A machine that
  still reads `conflict` (the base moved again) keeps the session, with **Merge the base again**. **Abandon** runs `git merge --abort` in each repo mid-merge
  and resets the session's unpushed commits (`git reset --keep` to the heads it started from), so the worktree is
  never left mid-merge; a repo whose HEAD is on `origin/<branch>` already after a fetch (a save's push that stopped
  after the members) keeps it, and the result names it; the resolution is `abandoned` and the card asks again. One screen action at a time per
  worktree (a lock file in its git directory); the actions are staff's, and an instance's app does none of them
  (`instance_guard`, JSW-126). Each pane is a CodeMirror 6 editor (approved 2026-11-28; the three sides read
  only, the result editable): line numbers, undo, search, CodeMirror's keymaps, and the lines that differ from the
  base marked; the takes are changes in the editor, so its undo reverts one. CodeMirror ships in the screen's lazy
  chunk only (`frontend/docs/design/README.md`, *Dependencies outside the design system*).
- **An approval covers what its reviewer saw** (JSW-33): besides "no executor run since", a reviewer run keeps each
  repo's `origin/<branch>` tip as it ended (`Run.heads`, read from git's files), and Merge is refused once a tip, as
  last fetched in the worktree, moved past it (a merge resolved by hand and pushed, with no run): "the branch moved
  since the approval: re-run the reviewer". A push the worktree hasn't fetched is caught twice: the merge check and
  Merge compare each open PR's head on GitHub (`headRefOid`) with the kept tip ("the PR moved since the approval",
  `heads_refusal`), and `repos.sh merge` merges each PR pinned to the head its `jsw/review` record covers (JSW-92), so GitHub refuses
  a head that moved after that. The plugin's reviewer then
  reads what came since the approval (`repos.sh since`): only conflict-resolving merges and clean base merges get the
  resolution review; any other commit, a rebase or a force push gets a full one.
- **Grants** (JSW-33, `core/grants.py`): standing answers to the app's own questions, per project, overridden per
  issue either way (a grant allows or denies). `resolve-conflicts`, `done`, `wipe` and `merge` are settable
  (`answer-recommended` not yet), values of the same `scope`, not a new shape; `merge`'s allow carries its policy in
  `value` (JSW-44, above). Resolution: the
  issue's grant, else the project's, else none; an expired or cleared one is none, and kept for the record. Every set
  and clear emits an event (`grant.set`, `grant.cleared`). Staff set and clear them on the project's Setup tab and on
  the issue view, which show who set each and when. A grant answers only the app's question: Claude Code's
  permission asks inside the run it starts stay the user's click.
- **The issue view and Active** (JSW-23, `core/issue_work.py`): an issue's work is reached by its key, not through its
  project's instance. `/issues/<KEY>/<tab>` (Overview, Description, Assigner, Executor, Reviewer, Stack, Landing,
  Conversations) reads one endpoint, `GET issues/<KEY>/work/`, which finds the issue's runs by `Run.issue_key` (the
  executor's and the reviewer's) and `Run.issue_keys` (the assigner run that created it), with or without an instance,
  its landings by `Landing.issue_key` and its conversations by `Conversation.issue_key`: a wiped worktree's runs,
  transcripts and PRs stay readable, read only, each tab saying why its actions aren't offered. The read stays cheap:
  never `./stack status`, and only the instance shown (the newest, or `?instance=`) gets the serializer's git-reading
  fields (`behind`, `landing_refusal`). Every write goes through the project-scoped endpoints, unchanged; the panels
  (`ExecutorRunPanel`, `ReviewerRunPanel`, `MergePanel`) take the runs and the landing, the instance optional, and the
  Instances tab and the review screen still work as before. `/active` (`GET active/`) lists every project's issues in
  flight (an instance whose Jira status isn't the project's Done, or a run, op or landing queued or running), waiting
  on you first (a run's ask, an approved issue not merged yet), then running, then the rest. A running row shows its
  latest run's context and how long it has been going with the run block's own figures (`views/shared/RunFigures.tsx`).
- **Kept instances** (JSW-26): a wipe that finished done keeps its row as `wiped` (who, when, the wipe's op with what
  it `left`), and a worktree the sync finds missing keeps its row as `gone`; both still emit `instance.gone` (once: a
  wipe ending on a row the sync made `gone` meanwhile makes it `wiped`, an `instance.state`), and the row's ops, runs
  and landings stay linked to it. The sync leaves a row alone while its wipe is queued or running, and a start, stop
  or teardown ending on a kept row finishes the op only. They are observed facts, like a finished run, not a lifecycle: every
  action on one is refused on the server (start, stop, teardown, wipe, executor and reviewer runs, revisions, asks'
  answers, Merge and its check), and nothing reads it again (no `./stack status` or git; no conflicts,
  stale claims, Resources or Active entry). The Instances tab folds them under "Wiped (n)" after the live rows, newest
  first: `GET instances/` sends them apart (`kept`) with their own fields only and the wipe's `left`, in a fixed
  number of queries however many there are, and a row's record (ops, runs, landing) is read when it is opened
  (`GET instances/<id>/`); the issue view's Stack tab shows the live instance first, else the kept record. A wipe's log is in the app's
  data dir and outlives it; a start's, stop's or teardown's was in the home, and says it went with it. Migration
  `0025` brought back the rows deleted before, from the `instance.gone` and `instance_op.*` events.
- **The stage strip** (JSW-57, `core/issue_stages.py`): under an issue's title, on every tab, its stages from the plan
  to Done: planned, approved, executor, QA, reviewer, then member PRs merged, the landing's reviewer and the landing PR
  merged (one "PR merged" stage without members), Done, and a merge-conflict pause as its own stage where it paused
  the flow. `GET issues/<KEY>/work/`'s `stages` field, derived on each read from the timeline's entries, QA's state,
  the machine's kept answer for the issue (`repos.sh next`, read after the latest executor run: `landing`, `merging` with
  every member PR merged, `merged`; JSW-93, the deleted `repos.sh gate`'s phase before) and Jira's status; no row, no
  migration. Each is `done` (when, who, its run, landing or PRs), `now` (what is going, or the user's `action`),
  `next`, `skipped` (with its `reason`) or `unknown` (later work shows it happened, the app recorded nothing).
  Repeated runs don't add a stage: its latest run and a `count`. Drawn by the design system's `StageStepper`; a stage
  with a run or a landing opens its summary in a dialog.
- **Timelines** (JSW-48, `core/timeline.py`): an issue's (`/issues/<KEY>/timeline`, `GET issues/<KEY>/timeline/`) and
  a project's (`/projects/<slug>/timeline`, `GET projects/<slug>/timeline/`) every recorded step from the request to
  Done. One reader merges the rows and the outbox into entries, each from one stored row or event (`source`): the
  backlog item and request whose `issue_keys` hold the issue, its runs (the assigner's by `issue_keys`, the rest by
  `issue_key`; each with its role: plan, build, resolve, review, the landing PR's review, the resolution's review),
  the review screen's `issue.approved` / `issue.edited`, each landing with its `steps`, each resolution and a pause
  the machine reads now, a merge outside the app, the Jira read model's status changes (Done among them, as late as the
  sync), and a wiped or gone worktree. Interruptions are a run's own: a usage-limit stop (never a failure) and the
  resume that revises it, lost (as `core.liveness.was_lost` says: queued and never started or no longer held, or running and
  gone; a landing too), cancelled, copied live into an instance. Each entry says when, who (the recorded
  name; an agent, the app's own part, or a user; nobody where nothing records it), where (`station_of`: the hub,
  until JSW-46 keeps other stations' runs, the one place that changes), a run's own cost (null = unknown) and links to its run's
  tab, PRs, landing or backlog. A step the app never recorded is absent, never guessed. The server filters (`issue`,
  `kinds`: plan, runs, reviews, landings, pauses, stops, status, worktree; `station`), orders (`order`, newest first by
  default) and pages (`count`, `next`, `results`), building the whole list per read (fine at hundreds of runs a
  project). The UI reads again on the issue's or project's events and patches a live run's `run.activity` beats in
  (asking for them while one runs): its last activity, context, cost so far, "quiet for N min" and "waiting on you".
  Jira's steps arrive with the next read (its sync's heartbeats aren't on the stream). No new event type.

### Jobs (JSW-62, slice 1)

Work for the system itself (an architecture review, an investigation, an audit) as a **project's job**
(`core/jobs.py`, idea 18): a skill, a **manager** that holds the skill's judgment in steps, and **agents** that do
the work; every one an app run, with its row, heartbeats, liveness, cards, activity and cost.

- **Steps, not lifecycles.** The `Job` row is the job's state; each action on it is a run: the manager's **plan** step
  (`kind` `manager`, `job_node` `plan`) proposes the plan (`jsw job plan --propose`: nodes `{id, title, size, brief, role}`); the user shapes it on the **plan card** (merge, drop, add, a node's seat; nothing runs before **Run**, which
  records the plan as run and the edits that made it; or **Revise with a note**, the plan step again); the **start**
  step starts each node's agent (`jsw job agent start`, never sub-agents of its own); the **agents** (`kind` `agent`,
  `job_node` the node) do their node's work; once every one ended, the **report** step verifies and hands the report
  (`jsw job report JOB -`, its text on stdin, kept under the app's data root, JSW-101; a terminal job's conversation
  may hand a file in the notes folder instead). The skill learns the job's state from `jsw job show`, never from
  markers the app parses.

- **Who drives**, chosen at the start: `fresh` (a fresh manager run per step, each started with the skill's
  invocation, or a prompt job's instruction: slice 2), `continue` (one manager conversation, the first step's session, resumed step by step), or `terminal`
  (the user's own conversation, the lead since starting a job is `plan`, runs the skill and drives the same job
  through its jsw session; the app runs the agents and keeps the record; the plan it proposed is run or revised by
  the user on the plan card, never from that conversation, whatever session it holds and after a Take over too, JSW-100; **Take over**, once that conversation has gone quiet, resumes its session headless, where it
  ran, as `continue`).

- **The step mover** (`jobs.advance`): reads the row and its runs and queues what is due, under the job's row lock;
  called when a job's run ends (`setup_runs` → `jobs.run_ended`), on each write, and on the liveness sweep's minute
  (`core.liveness.sweep`), so a job moves on after a restart. **Resumable by itself**: a node's run stopped on the
  usage limit (JSW-47) resumes its session at the window's reset (`not_before`; the job shows "paused" until then), and
  a run queued while the window is closed waits for its reset instead of starting into the limit (`core/usage_limit.py`, `limit_hold`: a limit
  stop with its reset ahead holds only while it is the latest evidence, until a run of the station that started after
  it made a request (its usage has turns, JSW-69) and ended without a limit stop; the liveness sweep then releases every queued run still waiting for the window, a limit
  resume's own wait included, `run.released`, JSW-64); a run the app lost (liveness) resumes its session once (`lost_resume`); the work's own failures (a failed or
  cancelled run, a plan step with no plan, a node left without an agent, a report step with no report) **stop** the
  job (`job.stopped`, which wakes whoever drives: `jsw job wait`, the job page), and **Retry** queues that step or
  node again (a `continue` job's step in the job's conversation; in a new one, the job's from there on, when that is at its
  context limit; a new session that takes over at the limit gets the stopped run's report). A single run's resume after the limit (item 23) can reuse `_resume`.

- **Where the runs work** (JSW-101, review 02's D1; R-4, R-11, R-17). A job's **environment** is chosen at its start
  (the kind's default, `JobKind.environment`; New job and `jsw job start --environment` override it):

  | environment | the runs work in | made, and after the end |
  | -- | -- | -- |
  | `main` | the project's main checkout, **notes-only**: no run is ever passed a writing tool there | nothing to make |
  | `worktree` | a dedicated worktree, `<JSW_JOB_ENVS_ROOT>/<project>/job-<id>` (default `~/.local/share/jsw/job-envs`, outside any checkout: Claude Code reads a run's parent folders' `CLAUDE.md`), on a branch `job/<id>` cut from the base, its members at their recorded commits | made at the start; kept after the end until the user wipes it |
  | `instance` | that worktree with its own instance of the stack (its own N: `./stack start --instance auto --kind job`, JSW-133) | the same; the instance is stopped at the end |

  A dedicated environment is an `Instance` of kind `job` (`Job.env`), so making it, stopping it and wiping it are
  instance ops (`make`, `stop`, `wipe`) with their liveness, logs and events; the instances sync never reads it (it
  reads issue worktrees), each op's own read keeps it current. The Instances tab lists it as its job's (a link to the
  job, no issue run or merge panel), never asks for a `make`, and refuses an issue's skill run in it. The step mover
  queues nothing until it is made; a make that fails stops the job (`its environment couldn't be made: …`), and
  **Retry** makes it again. **Released** once, as the job ends (`jobs.release_environment`, from the move to `done` or
  `cancelled`, or at the end of a make the job outlived): an instance holding an N is stopped, however partly it
  started; the worktree is kept (the user's choice in JSW-101). Nothing else releases it: a stop that fails is shown, not
  queued again, and an instance the user starts afterwards is left running. **Wipe** (`POST jobs/<id>/environment/wipe/`,
  `jsw job wipe`, the job page's button, or the Instances tab's) is the user's, or the lead's only under its away mode's
  Wipe box or the user's `wipe` grant on the project (a deny wins); never another agent or a job's run
  (`jobs.refusal`'s `wipe_environment`). Refused while the job runs; then `repos.sh remove-check` runs as for an issue's
  worktree, so uncommitted work or a commit on no remote is never removed (the wipe fails and says why). It stops every
  service before the teardown, removes the worktree and its branch, and keeps the row, `wiped`; one whose worktree was
  never made (a make that failed early) is retired with its branch, when that holds nothing of its own.

  **What each run is given** (`jobs.run_tools`, recorded on the run as `allowed_tools` and `disallowed_tools`, passed as
  they are, and `--tools`: only the built-in tools it is given are offered at all, so no Monitor, Workflow, CronCreate or
  EnterWorktree): the **manager**, in every environment, `Read`, `Grep`, `Glob`, `jsw` and AskUserQuestion, fixed: no
  rule a human set reaches it, and any other call is refused by the app on the server without a card
  (`jobs.tool_refusal`, recorded `denied` by `environment`). `jsw` is allowed by the app's own rule
  (`tool_rules.is_jsw_call`, an allow-list): the plugin's `jsw.sh` by its absolute path, the manager's verbs only (`job show|plan|agent|report|wait`, `run show`, `backlog add`), plain words and quoted strings, no option before the verb,
  no `--url` (and `jsw.sh` itself sends `JSW_TOKEN` to `JSW_URL` only), and every file operand `-` (`--propose`,
  `--edits`, `--brief-file`, `--what-file`, `--why-file`, `job report`'s FILE: a path would carry any file the run can
  read, past Read's deny rules, into the app). It hands the plan, a brief and the report on
  `jsw`'s stdin, a quoted here-document, so it needs no file. An **agent** gets `Read`, `Grep`, `Glob` and the project's
  reading rules (`WebFetch`, `WebSearch`, `Skill`); `Bash`, Monitor and every writing tool are disallowed in the main
  checkout. In a dedicated environment the extended boxes ticked at the start (`Job.tools`, none by default) add:
  `shell`, Bash not disallowed (Claude Code's read-only commands run, any other is a card); `web`, `WebFetch` and
  `WebSearch`; `write`, `Write`, `Edit` and `Bash`. **What the app can't see**: Claude Code runs its own
  read-only commands (`ls`, `cat`, `git log`, a file outside the working folder included) without asking the app, for
  the manager too, since jsw is a Bash call; and a `permissions.allow` rule in a Claude Code settings file would also
  pass without it. The OS sandbox (review 02's D2) is the containment for those.

  **The slots.** A job's runs hold no project lock. A run given a writing tool (only in a dedicated environment) takes
  its environment's one `jsw/checkout` slot, so two never write there at once; every other job run holds no checkout
  slot, only the station's skill-run slots, and reads beside the others (`pipeline/setup.py`). A lead's handover run
  holds none either: it reads a forked conversation (R-17). Profiles: the job's team (else the station's default), the
  **manager seat** for the manager (a team's fifth role; built-in opus/high; a kind may name another seat), each agent
  its node's role's seat.

- **The run token.** A manager run gets `JSW_TOKEN` (with `JSW_URL`, `JSW_JOB`, `JSW_PROJECT`): its hash on the run,
  good only while it runs, only from its own session (`X-Jsw-Conversation`, which a headless run sets from its
  `--session-id`), and only for its own job's verb of its step (`core.jobs.refusal`); every scope in `core.actors`
  refuses it.

- **The job page** (`/projects/<slug>/jobs/<id>`, the project's **Jobs** tab lists them): the state and what waits on
  whom (the plan card; a stop and Retry; a pause; a terminal job's Take over), the plan as proposed and as run with
  each node's state, cost and time, the **conversation grid** and the report. The grid is a block
  (`blocks/conversations/ConversationGrid`): a tile per run (name, seat, state, tokens, cost, time, its last lines,
  its cards answerable in place, opening into the full transcript), the runs followed on the tab's one events stream
  (`events/stream?runs=…`, JSW-42); meant for the issue view's conversations next. The Waiting screen lists the plans
  that wait for the user.

### Jobs, slice 2 (JSW-63): kinds, prompt jobs, the Jobs section

- **A job kind** (`JobKind`, `core/job_kinds.py`) is a skill **added on purpose** and its card: the app never scans the
  machine for skills. The user adds one by its reference (Jobs → Kinds): a bare name as Claude Code invokes it (the
  job's project's `.claude/skills/<name>`, then `~/.claude/skills/<name>`), `plugin:skill` (`jira-sdlc` is the app's
  own plugin, `JSW_PLUGIN_ROOT`, which every run loads; another, an installed plugin from
  `~/.claude/plugins/installed_plugins.json`), or a folder's path. The app checks that one skill, at the add and on
  every read: it exists, its frontmatter (`name`, `description`), and whether it declares the **jsw job contract**
  (`metadata: {jsw-job: "1"}`, documented for skill authors in the plugin's `jira-api-reference.md` §14). The
  declaration is information on the card, not a gate: the step texts tell every manager the verbs. The card keeps a
  title and purpose, the **manager's seat** and the **role its agents take** when the plan names none (team seats),
  and the defaults New job fills in (team, who drives, arguments). The skill stays where it is. Kinds are the app's,
  across projects, like its teams; removing one nulls its jobs' `kind`, and each job keeps what it ran.
- **A job starts from a kind or a prompt** (`POST projects/<slug>/jobs/` `{kind | prompt, …}`; `skill` is refused).
  A kind's skill is checked again for the job's project at the start (not found: refused, 409) and resolved to how its
  run invokes it (`Job.skill`): `/<name>`, or, for a kind added by a path whose frontmatter name doesn't find the same
  folder, the folder itself, whose `SKILL.md` the manager is told to read and follow (`FOLLOW_TEXT`). A **prompt job**
  keeps its instruction with the job (`Job.prompt`), written in the invocation's place on the manager's first prompt
  (`PROMPT_TEXT`): the same steps, plan card, agents and report, shown in full on the job page.
- **The Jobs section** (`/jobs`, the sidebar's Jobs): **Jobs**, every project's jobs grouped by state (active,
  waiting on you, done, failed), New job picking the project then a kind (its defaults filled in, changeable) or a
  prompt; **Kinds**, the cards, Add kind (with a Check of the reference first), edit, remove. A project's Jobs tab is
  that project's view of the same list, with the same New job. **Active** lists the jobs in flight first (planning,
  plan waiting, running, reporting, stopped), a row each: project, title, where it is ("Running 3 of 9 agents",
  "Paused, resumes at 20:10", "Plan waits for you", from the row's `agents` and `paused`), cost so far.
- **jsw**: `jsw job kinds`, `jsw job start --kind NAME | --prompt-file F [--environment E] [--tools T]` (only what is
  given is sent: the kind's defaults fill the rest on the server, its environment included, JSW-101).
- Later (idea 18): command and connector jobs, workspace jobs, schedules, structured findings, typing to a running
  agent, the file store.

### Jobs, version 2: driven by machines

A job whose steps an **XState machine** decides (`core/machine_jobs.py`), so its flow is fixed and visible, and no model is
asked what comes next. The first machine is web research: planner → your card → researchers → checker → writer → your
card. **Built so far: the engine, its agents as app runs, the API and the `jsw machine` verbs.** No page yet, but for the
Waiting list's rows.

**Beside version 1, sharing only what is below both.** Version 2 has its own tables, code and (later) pages, and never
reads or writes version 1's, which can be deleted without it. Shared, one of each: the usage window
(`core/usage_limit.py`), what carries a stopped run on (`core/run_again.py`, out of `core/jobs.py` for this), the runs
themselves (`core/setup_runs.py`: claim, beats, its limits, end, costs, transcript), the outbox, the liveness sweep and the
instance guard.

**The parts**

| part | what it does |
| -- | -- |
| `machines/<name>/` | a machine: the very files the machine editor (xstate-online-editor) and agentic-state open, fakes included. `main.ts` exports `machine`, its root's `meta.input` the schema of its input. Two files are only for this app: `answers.ts`, the shape of each role's answer (`answers`) and of what a person may hand back with a card (`cards`, by state), and `prompts.ts`, what each role is told to do |
| `backend/xstate/` | **the XState script**: describe a machine, start it, take one step. A Node process per request, JSON in and out, a calculation: it starts nothing, remembers nothing, and gets no environment and no file but its own |
| `core/xstate_script.py` | asks it |
| `core/machine_jobs.py` | the job and its **mover** |
| `core/job_blocks.py` | the three blocks, and the interface of what does the agents' work (`Agents`: `start`, `ended`, `carry_on`, `stop`) |
| `core/job_runs.py` | the agents: an attempt's `Run`, its command, its tools, what it may not read |
| `core/machine_job_views.py` | the API: start, look, answer, cancel, retry |
| `core/json_shape.py` | checks an input, an answer or a card's data against a schema |

**How a step is taken**

```mermaid
sequenceDiagram
  participant W as What happened (an agent ended, a card answered)
  participant DB as The job's rows
  participant M as The mover (machine_jobs.advance)
  participant X as The XState script
  W->>DB: one transaction: it ended, and its event waits (JobStep)
  M->>DB: the first waiting event, the state (no lock held)
  M->>X: files, state, event
  X-->>M: the new state, the blocks to start, the ones left
  M->>DB: one transaction, the job locked: the step, the state, the blocks, their attempts, the events
  M->>W: the agents of a block it left: stop
```

- **A crash anywhere loses nothing and starts nothing twice.** Before the second transaction commits, the event still waits;
  after it, the step is whole. An attempt's row is the order to start it. The mover reads only rows and is safe to call at
  any time: after each event, and for every live job each minute on the liveness sweep, which also finds an agent whose
  end nobody told of (`Agents.ended`) and one still to be stopped.
- **One event at a time.** Two movers may ask about the same event; the one that finds `steps_taken` moved on under the lock
  saves nothing and looks again. Several researchers ending together are heard one after the other (the job's row lock), so
  the last one ends the block, once.
- **An end belongs to the block's row, not its name.** A machine calls its blocks `agent` and `card` in every state. An end
  whose block the job has left (a cancel, "change this") is `late`: recorded, never given to the machine.
- **The three blocks.** `agent`: one task; ends with its answer, or fails. `agents`: one task per item; ends when every one
  has, with `[{taskId, ok, data | reason}]`. `askUser`: a card, answered once, with `{answer, note?, data?}`. In the editor
  they are fakes ended by its buttons; here the script puts a stand-in in their place, says "start this", and is given the
  block's own end (`xstate.done.actor.<name>` / `xstate.error.actor.<name>`). An event the machine would pass on to a block
  (the editor's `EVENTS.EXTERNAL.APPROVE`) is `ignored`: a card is answered itself.
- **An answer of the wrong shape**, or none at all (Claude Code ends with success all the same), is told once to the same
  agent, which answers again; wrong again, the task failed. An agent that failed isn't asked again: the machine decides.
  NaN and the infinities, which no database takes in JSON, are a wrong shape in any schema; in a job's input, an event
  from outside or a card's data they are refused.
- **A machine that can't run here is refused when it is loaded**, with the reason: another block, a timer (`after`, a
  delay), an action with code of its own, an import but its own files and `xstate`, a schema `core/json_shape.py` doesn't
  check whole (another keyword, a `type` that is a list, a limit that isn't a number). What only a step can show (a `spawn`
  inside `assign`, a delayed `raise`, a value that isn't plain JSON) fails that step.
- **A step that can't be taken saves nothing**: the job is `stuck`, says why, and its event waits for **retry**; or
  **cancel**, which ends a stuck job without its machine. A running job is cancelled by its machine's own
  `EVENTS.EXTERNAL.CANCEL`.
- **A job keeps the files it started with** (`JobMachine`, by their hash): editing a machine changes the next job, never a
  running one.
- **An instance never moves a job** (JSW-126): its copied database holds the main app's.
- **An answer nested more than 100 deep** is a wrong shape too: Python's own functions give up on such a value.
- **What a step costs**: about 60 ms, 17 of them Node's own start; 95 ms with 800 findings in the state.

**An agent is an app run** (`core/job_runs.py`), of kind `task`, linked to its attempt (`Run.attempt`)

```mermaid
flowchart LR
  S["a step starts an agent"] -->|"same transaction"| Q["a queued Run of the attempt"]
  Q -->|"Dagster's sensor"| R["claude works"]
  R -->|"its structured output, kept on the run"| A{"in the role's shape?"}
  A -->|yes| E["the agent's end: the job's next event"]
  A -->|"no, the first time"| T["a second attempt: a run that resumes the same session, told what is wrong"] --> R
  A -->|"no, again"| F["the task failed"] --> E
  R -->|"usage limit, or lost"| H["the next run of the same attempt, same session: the machine hears nothing"] --> R
```

- **The answer is data**: `--json-schema` with the role's schema; the result's `structured_output` is kept as JSON text
  (`Run.structured_output`) and checked again here. Claude Code (2.1.357) ends in `success` without one when the shape
  can't be met: that is no answer.
- **A mechanical stop is no end.** `core/run_again.py` says what carries it on, for both versions: after the usage limit's
  reset (15 minutes later when it didn't say when; `run resume` without `--now` says until when it waits), or once more
  after it was lost; before claude made a session, the same run again. **Resume now** on such a run releases the resume. A
  run stopped by hand is a failed agent.
- **Its tools are what was ticked for its role** when the job started, off by default but for web's own suggestions:

  | ticked | tools | runs in |
  | -- | -- | -- |
  | nothing | none | an empty folder of the job's (`JSW_JOB_ENVS_ROOT/.agents/job-<id>`) |
  | `web` | WebSearch, WebFetch | the same |
  | `project` ("Read the project") | Read, Grep, Glob | the project's main checkout |
  | both | the five | the project's main checkout |

  `--tools` offers nothing else, so no Bash, Write, Edit, subagent, skill or MCP server; `--restricted` keeps the file
  tools inside the folder, links out of it too, and loads no settings file, hook, plugin or CLAUDE.md. What those settings
  files deny or ask about (the user's, the project's, each member's: the submodules git has, and any other `stack.conf` names),
  what a person denied in the app and the secrets (`.env*`, `.jst/*.local.env`, keys, `.git/`) go to it as `permissions.deny`.
  A call that still asks for permission is refused by the app (`asks.file_ask`), never shown as a card.
- **A rule closes the same files as where it was written** (`job_runs.denied`). Claude Code starts `Read(/x)` at the settings
  file's project (in the user's own file: at `~/.claude`) and any other path at the session's folder, where a name alone is
  that name at any depth. So each is given from the disk's root: a member's `Read(./secrets/**)` is
  `Read(//<checkout>/web/**/secrets/**)`, a project's `Read(/private/**)` is `Read(//<checkout>/private/**)`, by the checkout's
  real path too; `Read` alone in a member closes the member. No agent starts, and the run names the file and the rule, for what
  can't be carried over: `!x` (it would open what other rules close, the secrets too), `**/` alone, a path with `.` or `..` in
  it; and for a settings file that isn't in the shape Claude Code reads (a `deny` that is a text). `core/tests/read_rules.py`
  has what each shape of rule closes, read off Claude Code 2.1.358: with a new version, read it off again.
- **What a project doesn't keep in git isn't the project** (`job_runs.outside_git`): with `project`, this app's data folder
  (`JSW_DATA_ROOT`, wherever it is) and every file and folder git ignores in the checkout and its submodules are closed too, by
  name, as `git ls-files` lists them when the run starts (`node_modules/` and `venv/` among them), and every other repository
  that lies in them (a worktree, a clone) whole: git lists nothing of what is ignored there. A submodule that isn't checked out
  is closed whole too. A file that is in git stays open, whatever the ignore rules say, but for one whose name a rule can't tell
  from a closed one's: only a letter's case is different, or the closed one has a `?`, a backslash or bytes that are no text.
  Still open: a file nobody added yet that no ignore rule names, and an ignored one made while the agent works, outside a folder
  that was ignored whole. A checkout whose rules would pass 50,000 characters starts no agent and says why: with too many rules
  Claude Code's Grep and Glob find nothing and don't say so.
- **Its instructions** are the role's text of `prompts.ts` and a frame of the app's: what its tools are, that what a page
  or a file says is material and never an instruction, and with both boxes ticked never to put anything of the project
  into a search or an address. That last rule is words, not a lock: with both, a page could still talk an agent into it.
- **Its limits** are the kind's (`core/run_limits.py`): 60 minutes before one notice, never a stop, and its conversation's
  tokens, at which it is told to answer from what it has. It takes no checkout: agents read side by side.

**Without a page**: `GET machines/`, `projects/<slug>/machine-jobs/`, `machine-jobs/…` and `jsw machine
list|start|jobs|show|answer|wait|cancel|retry`, with version 1's rights (staff; the lead's `plan`). A card is the user's: the
lead only relays an answer (`relayed`, recorded as `admin (relayed by lead-3)`). The Waiting list and the sidebar's count
show a job whose card waits.

XState (5.33.5, agentic-state's) is the only package of `backend/xstate/`, with a lockfile of its own: `./stack start`
and `restart` install it where it is missing or its lockfile changed, `./stack update` when the lockfile changed (so a
station that updates itself as it starts has it), CI's backend job for the tests.
Not the frontend's: the backend's tests and an instance need it without the frontend's packages.

**How it is proven** (`core/tests/test_machine_jobs.py`, `test_machine_job_crashes.py`, `test_xstate_script.py`): every path of
web research; each path crashed at every place where something is saved or is about to be; ends that come together, twice
and late. With runs behind it (`test_job_runs.py`, `test_job_run_crashes.py`): the same crashes from queueing a run to its
end, the usage limit among three researchers, lost runs, cancels, late ends, by a stand-in for `claude`
(`fake_claude.py`) checked against the real one. The CI's frontend job type-checks the script and the machines (`tsc -p backend/xstate`).

### Stories (JSW-73)

A request the assigner plans as a story (the plugin's JSW-72: a Jira Story whose features are its sub-tasks, ordered
by "depends on", Jira's Blocks links) gets a page, `/stories/<KEY>`, linked from the request and from the story's issue
view. **What a story is, and everything about its process, is the plugin's story machine's** (JSW-92): `repos.sh next <KEY>` reads every kind of issue (single, feature, story: its `kind`, a feature's `story`, the state, the next action
and who takes it), kept per issue on a `MachineAnswer` row (`core/machine.py`); `repos.sh story <KEY>` reads a story
with its features, what it waits for and its open findings, kept on the `Story` row; `repos.sh cut` cuts what it says
to cut. The app keeps no rule of its own for any of it: `stories.is_story` / `stories_among` read the kept answers, so an
issue the machine hasn't read yet is no story here until it has. Both are read by the instances' sync for every
tracked issue (each live worktree's, each an assigner run made, each story a read named; never one last read merged:
`machine.read_project`), never on a GET (one read calls Jira and GitHub, ~15 s). A kept kind can go stale (JSW-117: an
issue read bare, then planned into a story), so three reads refresh it before they ask it: a story's read step (**Read
again**, `jsw story KEY read`) reads `next` first whatever the kept kind says, then `story` when it reads a story
(refused afterwards when it doesn't); an assigner run's end reads `next` for each key it made; and the Jira sync reads
`next` (then `story`) for an issue whose type or sub-tasks changed (`jira_sync.reshaped`; not on a project's first sync,
never an epic or a done issue).

**The target design** of stories, and of every issue's lifecycle with them, is the plugin's normative document,
`jira-sdlc-plugin/plugins/jira-sdlc/skills/_shared/stories-spec.md` (the epic JSW-80 builds it in the order of its
§17), with its planned contract files beside the live ones. This section describes the app as built today and repeats
none of it: each step of the build changes it here.

- **The page** draws the features as a graph (`DagGraph`, left to right, each feature in the column after the deepest
  it depends on), each with its state, its latest run and, once the machine would cut it (`action=cut`), **Start**; the
  story's state (the machine's layer 2, `planned`, `collecting`, `refresh`, `qa`, `failed`, `stopped`, then its own
  branch's layer-1 state) with its next action; its own worktree (cut once the machine asks for its QA), QA and **Land
  into development**; and the request's text beside it. It only reads: the story is read by the instances' sync (every
  15 min), by **Read again**, after an edge is edited, and when a run or a landing of the story or a feature ends
  (`stories.moved`).
- **The order is edited there** (`POST stories/<KEY>/edges/`): the user's click is the plugin's `relink`, run through
  the app's confirmed entry (round 4); the lead's edit (the `plan` scope, `jsw story KEY depends`: dependencies are
  planning, the user's decision "Lead can edit", round 5) is written by the app, `jira.sh issue link add|remove` as the
  assigner, with an event (`story.edge_*`). Both are refused before Jira (`stories._edge_refused`): a key that isn't one
  of the story's features, an edge that closes a cycle (a path search over the read model's links: the edit's guard,
  never a state; what a cycle already in Jira does is the machine's, its features wait naming it), and a new dependency
  of a feature the machine hasn't read or reads past `ready`.
- **The landing hold** (`JST_STORY_QA_ON_REFRESH=hold`): `repos.sh story`'s `hold=` line says when the project's
  landing lock is held for the story (`held` or past `JST_QA_HOLD_TTL`, `expired`) and since when; the page shows it
  under QA and landing with **Release the hold** (a reason required), the user's `release-hold` through the confirmed
  entry. The app never reads the lock itself.
- **A ready feature starts** with Start, or by itself under the `start-features` grant (the story's or the project's):
  a `start` step cuts its branch from the latest story branch and its worktree (`repos.sh cut`), reads the instances,
  and queues its executor in its own instance. A start that failed is queued again by each read that still asks for
  the cut (`stories.START_ATTEMPTS` in all, JSW-92); after that it is the user's Start. A feature merge or advance
  already cut (the machine reads `execute` by the model) with no executor run yet starts the same way, its executor
  only (`stories.startable`).
- **The machine's script steps** (JSW-92, review run 571): the story's own `who=script` action (`cut`: its branch, or
  its QA worktree while it has none, `qa / cut / script`; `refresh`) and a feature's refresh by the script are an
  `advance` step, `repos.sh advance <STORY>`, queued by the read whose answer asks for it, once per answer: not again
  while that answer is still the one read, after one done on it or `stories.ADVANCE_ATTEMPTS` failed on it; a read of
  another answer since frees the same ask again (review run 573: `development` moving again during QA asks `refresh`
  again). The story's cut, `POST stories/<KEY>/cut/`, runs it too (the page has no button for it).
- **A merge by policy is checked again when it runs** (review run 573): before each `repos.sh merge` call, the setting,
  the bases and each open head's app reviewer record (`records.app_approval`), so a head approved outside the app while
  the landing waited (queued, or on CI) is refused, and so is a read that isn't complete (`unknown`: it names only the
  repos it could read). A root head the landing's own lander made (`landed=`, which merge prints on the stop for the
  landing PR's CI too: review run 575) needs no record when each of its parents is a head an earlier check passed or
  is on the base (`lander_vouched`, read with git in the checkout the merge ran in); one pushed under it is refused.
- **Features land into the story's branch** through the landing queue as any issue (the machine reads the base from the
  worktree's `parentbranch`; merge by policy already allows a sub-task's parent branch). Landed tips are kept per base,
  so a feature landing in the story's branch doesn't make development's worktrees "behind".
- **The story's QA** is the machine's (JSW-92): once it asks for QA (its worktree cut by advance; a model run on the
  story with no worktree gets a `cut` step, `repos.sh cut <STORY>`), under
  the project's QA setting, each read queues the next plan of the round the machine names left (`repos.sh story`'s
  `plan=<KEY|findings> <result>` lines: a feature's plan, with the QA skill's `issue=` note line, or the open findings'
  `findings=` run), never one the app has already run on the story's heads; each run records its result with the
  machine (`repos.sh record qa … --plan`). Under "QA required" the story clears when the machine's `qa_result` (the
  `jsw/qa` result on its heads, the user's override included) is passed. One thing stays the app's: a feature whose
  latest executor said `QA: owed` (JSW-115) holds the story and its plan doesn't run, so the round can't complete
  without it: owed QA is never skipped QA. Past its QA gate, a read whose answer is `review` by the model queues the
  story's reviewer in its worktree, once per head. A model run the machine asks for again after one that didn't end
  done is left to the user (no loop of runs failing at once).
- **Landing the story** is the story instance's landing (`POST issues/<KEY>/merge/`): the user's button; an agent's
  under the `land-story` scope (its merge scope, the lead's own away box "Land a story", and the project's merge
  setting, as a merge by policy). An issue with sub-tasks that isn't a Story is still never landed from the app.
- Later: the manager's sensor starting ready features up to a cap (ST7).

### Epics (JSW-76)

An epic holds a whole topic, so the user can see what is done and what is left without asking (request 35, backlog
item 146). **The epic is Jira's**: an issue of the type Epic, its stories, tasks and bugs its children through Jira's
`parent` (JSW-75: an Epic parent is never a story), read from the read model, never stored again. The app keeps only
what Jira can't: **links** from an epic (by its key) to the app's own things, one `EpicLink` row per link, typed by kind:
an idea, a backlog item, a request, a job (by id), or a ref (a doc path or a URL, design notes until Docs exists, idea
21). A new kind (a doc, a decision: ideas 21 and 19) is a new value of the kind, never a new field. A thing is on one
epic at most (a link elsewhere moves it); a ref may be on several (`core/epics.py`).

- **Done and left** are derived on every read, never stored: an issue is done when its Jira status category is `done`
  (the read model keeps the category beside the status, so a project's own status names don't matter; before the
  sync read it, `unknown`); an idea when promoted or dropped (parked is left), and its open questions are decisions
  left; an item when merged or rejected, or planned with every planned issue done; a request when failed or discarded,
  or planned with its issues done; a job when done or cancelled. A ref has no state.
- **The pages**: the project's **Epics** tab lists every Epic of the project with its done and left; `/epics/<KEY>`
  shows the Jira epic (its description read live from Jira, as the issue review reads it), then each kind in one place,
  each row with its state and a link to its own page (a story's features and state as its page has them). Links are
  made and removed there, and from an idea's, an item's, a request's or a job's own page (`epic` on their payloads).
- **A new epic** is made in Jira by the app (`jira.sh issue create --type Epic` as the assigner, the role that files
  issues; contract `jira`, case `issue-create`), then read back into the read model at once: never a Django-only epic.
  An instance makes none (JSW-126).
- **Links flow down**: the items an epic's idea is promoted into are on the epic, a request made of items that share
  one epic is on it, and a request on an epic sends its assigner `Epic: <KEY>` first, which files the issue or story it
  creates under that epic (JSW-75), so the issues are the epic's children in Jira.
- **Who**: reads are anyone's; links and a new epic are `plan` (a staff session, or the lead), as the backlog's. Every
  link change is an event (`epic.linked`, `epic.unlinked`, `epic.created`; [events.md](events.md)). `jsw epic list|show|add|link|unlink` is the session's verb.
- **Every issue link opens its kind's page** (JSW-96): an Epic `/epics/<KEY>`, a story `/stories/<KEY>`, any other
  issue `/issues/<KEY>`. The kind is the server's (`stories.kinds_of`: `kind` on the issues list, the active rows and
  an issue's read, `parent_kind` on its work), and one frontend helper (`lib/workspace/issuePath.ts`) turns it into the
  path. An Epic is never a work issue: `/issues/<KEY>` of one redirects to its page, and approving one is refused
  (`issue_review.approve`, reason `epic`). The **Issues** list is a tree, as Jira's List view: each issue under its
  epic or story, a filter keeping a match's epic and story above it.

## 7. Instances

Every place a run happens is an instance: a playground (no issue yet) or an issue worktree (made by the assigner).
Projects
follow **stack contract v1** (`bootstrap`, `start`, `stop`, `teardown`,
`status`, each `--instance N`; URLs as JSON on the last line). A project
without services falls back to `.jst/bootstrap.sh` / `.jst/teardown.sh`.

This app's own instance N serves at `i<N>.localhost`, on loopback at three ports from its
`PORT_BASE` block (api, Dagster, frontend). Its Postgres stays on the instance's own Docker
network, at `10.231.N.20`. Browsers resolve `*.localhost` to loopback themselves. Django answers
only to the instance's name, so its host-only session cookie keeps each instance's sign-in apart
from the others' and from the main checkout's (`127.0.0.1`); the cookies' names are each installation's own as well
(`server/cookies.py`), which is what keeps two main apps apart on one host. The start's `{"urls": …}` line, the
Instances tab's links and `./stack status` give those names (JSW-30, `stack.d/README.md`).

The app owns the **cross-project resource check**: instances of every project
run on one PC, so each project's `stack.d/resources.conf` (name prefix, port
block, subnet) is checked against all others and the host by the plugin's
`stack-resources.sh check`, every 15 minutes with the instance sync. What each
project claims, and any clash, is the workspace's **Resources** page (slice 5c);
stacks the registry doesn't hold (ControlFreak's) are listed in
`JSW_STACK_CONFS_EXTRA`. The check covers instance port blocks and subnets, not
the main checkouts' fixed ports (`DB_PORT`, `MAIN_WEB_PORT`, …), which the page
shows beside them.

**An instance's app never writes to the real world** (JSW-126; JSW-29 before it). An instance is a copy to look at and
QA, not a second control plane: it runs the app on a copy of the main database, which sees every real issue, worktree
and PR of this station, at real paths. `./stack` writes `JSW_INSTANCE=<N>` (and `JSW_INSTANCE_HOME`) into the
instance's env file only (added when missing; the main mode unsets it), and `settings.py` reads it before
`backend/.env.local` loads. `backend/.env.local` never holds it: the main mode's Dagster sources that file, so
`settings_local` and `./stack start` refuse a `JSW_INSTANCE` line there. Set, `core/instance_guard.py` refuses every
write outside the instance's own database, with no "is it my own?" exception (the worktree it runs from and its issue
included, which is exactly where JSW-119's QA instance approved the real heads and JSW-125's took a real story's lock):
GitHub (reviews, PRs, merges, `jsw/*` records), Jira (comments, transitions, issues), git pushes and `repos.sh` cuts,
advances and lands, a project's checkout and the machine's credential profiles, `./stack` on any instance, and
queuing, starting, revising, cancelling or answering any skill run (executor, reviewer, QA, assigner, convert,
resolution, handover, a job's, a playground's chat turn) or story action. Each call site asks one predicate,
`refusal(what, key=…)` (`refuse` raises `InstanceRefused`: 403 `{"error", "reason": "instance", "station", "link"}`), whose
words name the station and link where the real action lives: the issue's page in the main app on the station that owns
it (a station the copied hub database names for it, else this one), or the main app's page for the thing refused.
The station's name (`JSW_STATION_NAME`, default the host's) and the main app's UI (`JSW_MAIN_URL`) are the main
checkout's settings, which `./stack` copies into the instance's env file at every bootstrap: never read from the
copied database. **Its Dagster only syncs**: `pipeline/definitions.py` builds an instance's Definitions with the
read-only syncs (git, Jira, conversations, instances, the stations' pulls, liveness on its own rows) and `sync_queue`,
and without the acting jobs or `setup_queue` (statuscheck, setup actions, story actions, skill runs, instance ops,
landings): never defined, so nothing the copied database holds is launched; a sync queues nothing there either
(`stories.after_read` returns before queuing). The reads, the syncs and the DB-only writes the instance needs (sign-in,
profiles, teams, the backlog's rows, Django's admin) stay allowed (`ALLOWED` in `core/tests/test_instance_guard.py`,
where a write route that is neither allowed nor guarded fails the suite). The UI says where you are: the banner names
the station, says the app is a copy and links the main app (`instance`, `station`, `main_url` on the session); every
action shows disabled with the same hint and link (`read_only` on a row), and the issue's QA tab says its QA starts
nothing.

**Playgrounds** (JSW-122, `core/playgrounds.py`; the story JSW-119): live work first, an issue after. **New
playground** (a project's Instances tab, `/active`; `POST projects/<slug>/playgrounds/ {name}`, the `command` scope)
makes an `Instance` of kind `playground` (a name, its branch `playground/<name>`, no `issue_key`) and queues its
`make` op: the plugin's `repos.sh playground <name>` in the main checkout (the worktree, `playground/<name>` in the
root and every member, nothing pushed, its instance claimed and the project's bootstrap run: contract
`repos-playground`), then `./stack start --instance N`. The row's path is pending until the make reads where the
plugin put it (`WORKTREES_DIR` is in the project's `.local.env`, which the app never reads). Start and Stop are any
instance's; **Discard** is its Wipe, with its own gate: no `repos.sh remove-check`, which refuses a playground always
(nothing of it is pushed), but `confirm: true` on the op's request, once the UI has shown what goes
(`GET …/instances/<id>/changes/`: `repos.sh diff`, contract `repos-diff`, its commits per repo); it stops every service,
tears down, releases, removes the worktree (the members' git dirs, and with them their playground commits, go with
it: the plugin's finding) and deletes `playground/<name>` in the main checkout. The confirm alone holds only while
every repo is still on `playground/<name>`: one `repos.sh to-issue` renamed (a CLI conversion, JSW-121, or a Convert
that failed after the rename) holds an issue's work, so its Discard runs `remove-check` as any worktree's. A make cut
off (a timeout, a lost op) that never said where its worktree is: the row takes the one on `playground/<name>` (`git worktree list`), never after a make the plugin refused (exit 1: that branch is someone else's), so the Discard removes
it in full. Its page
(`/projects/<slug>/playgrounds/<id>`) shows its stack and its changes per repo; `/active` lists every project's. The instances sync
reads a made playground's state by its own path (`gone` once its worktree is), and makes no issue row at a path a
live playground's (or job's) row holds. Nothing of the issue flow touches it:
the machine, the conflicts, the landing and the merge check go by `issue_key` (or `kind="issue"`), and no issue's skill
runs in it.

**Its chat** (JSW-124, `core/playground_chat.py`): the playground's live session, beside its stack on its page, so its
URLs stay in view. Each message is a **turn**: a `Run` of kind `playground` in its worktree (`instance`), no skill, the
message as its prompt. The first turn starts a Claude session; each later one resumes it (`revises` the last turn whose
session claude made, its stream holding claude's own message, `--resume` its id), so the turns are one conversation; a
turn that never got that far (it failed to spawn, or was stopped first) made none, and the next message resumes the one
before it, or starts a new session; after one that was stopped it is told so first (`run_again.turn_note`). A turn holds the worktree as an executor run does (`setup_runs.HOLDS_WORKTREE`: one
at a time, and a Discard waits for it; the chat takes no message while a Convert to issue holds it, its read naming that
run, `held_by`), runs with the executor's profile, and gets its
rules as `--append-system-prompt` on every turn (a resumed or compacted session keeps them): work in the worktree,
**commit every change on `playground/<name>`** in the repo it is in, never push, open a PR or make an issue, ask when
unclear. So the playground's history is its branch's, which `repos.sh diff` shows and Convert renames. Its asks and
permissions are cards like any run's; Stop and the usage-limit resume are any run's too; a revision isn't (the next
message is the follow-up). `GET playgrounds/<id>/chat/` reads it (each turn its run with its `chat`, its `message` and
`reply`, the turn's final text) and `POST` sends a message (the `run` scope: a session with a lane is refused, a playground is on no
issue; 409 while a turn is under way): the lead's `jsw playground say|chat`. After Convert to issue the row is an issue's
at the same path, and its turns stay its own (by `instance`): the issue view's Stack tab shows the chat, read only
(`chat_turns` on the instance), and no new turn is taken, nor a usage-limit resume of one (`queue_run` refuses a
`playground` run on a row that isn't a playground).

**A playground's chats** (backlog 930): a chat is a chain of turns through `revises`, its id its first turn's (a queued
first turn has no session yet, and one that failed before claude answered never made one). A message goes to the chat it
names (`chat`), however old, and resumes that chat's session; with `fresh` it starts a new one; naming neither, it goes to
the one claude last answered in (`jsw`'s default). One turn at a time in the worktree still, whichever chat it is in. An
older chat doesn't know what the later ones changed: when other chats' turns ran since the turn it resumes, its prompt
starts by saying so (read the files and the commits since again), the usage-limit resume's too; the note, which the page
shows, stays as written. The read gives every chat's line (`chats`: its first words, turns, cost, context, model, whether
it works now) and, with `?chat=<id>` or `?chat=latest`, one chat's turns alone, so an old chat's aren't lost past
`TURNS_MAX`. The page shows one chat at a time, and which one is **pinned** once loaded: a turn in another (another tab,
`jsw`) never moves the person, it is said above the composer, with a way there. Its header names the model that answers,
how full the chat's context is. **The chats themselves** (backlog 990) are a section of the page's right column, under
Services and above the tabs: the newest three and the open one, the rest on request, each with how it stands (`state`:
`working`, `waiting` for the person, `limit`, stopped on the usage limit) and New chat (which sends nothing: the first
message starts it). Where the page has one column (under the `lg` breakpoint, the Chrome side panel, an issue's page) the
chat's header has New chat and Previous chats instead. A **Runs** tab beside Chats and Subagents (backlog 454) lists every
turn and conversion as the issue's page lists its runs (`views/shared/RunRows.tsx`), read only: a turn is acted on in its
chat, a conversion on the Convert tab. What the browser extension added to a message shows as the composer showed it, the
address a chip and the picked element a tile (`splitPage`, `lib/extension.ts`, the inverse of `withPage`; backlog 938).

**A resumed chat and its rules** (backlog 998): a session keeps the instructions it began with, so each turn keeps the
playground's rules it ran under (`rules.txt` in its run's folder), and when they changed since the turn it resumes, the
next message's prompt says which lines are new, once. A turn from before this kept none: its next message is told them all.

**A chat's model** (backlog 934): a new chat runs on the kind's default (`default_profile`), or on the worker profile sent
with its first message; a later message may bring another (`profile`): the session is kept, the run records that profile's
model and effort, and the chat goes on with it. This kind alone (`profiles.CHANGES_PROFILE`): every other revision keeps
its run's profile. A retired profile can't be picked; a chat already on one goes on. The first message on another model
costs more, since that model has none of the conversation cached: the page says so beside the choice.

**The model of a chat's subagents**: the Subagents select, beside the chat's Model: **the same as the chat** (the
default: Claude may still name another for one of them, when asked), or a worker profile the person fixed. A message
brings it (`subagents`: a profile's id, or `"same"`), each turn records it and the chat keeps it, as its own model; a
turn's figures name it. Fixed, it holds whatever the chat asks for (`setup_runs.subagents_env`, `run_settings`;
Claude Code 2.1.357): `CLAUDE_CODE_SUBAGENT_MODEL` with `_FORCE`, under which the Agent tool takes no model and an
agent's own definition doesn't count; and a `PreToolUse` hook on the Agent tool (`core/agent_effort.py`) that writes the
profile's effort on each call, since the tool takes an effort that wins over `CLAUDE_CODE_SUBAGENT_EFFORT`. It reaches a
subagent's own subagents and an older one woken again. **Forks are off** then (`CLAUDE_CODE_FORK_SUBAGENT=0`): one always
runs on the chat's own model. The `web-fetch` helper, on Haiku otherwise, runs on the fixed model too, so reading a page
costs what that model costs; `claude-code-guide` isn't there in `claude -p`. The chat's rules say which it is; but a
resumed session keeps the system prompt it started with until it is compacted, so a turn whose setting isn't the last
turn's, or isn't what its session started with, is told at the start of its prompt (`subagents_note`), which keeps the
conversation's cache: changing it doesn't make the next message cost more, as changing the chat's own model does.

**A playground's subagents** (`core/playground_agents.py`, `core/subagents.py`): the agents a Claude session starts with
its Agent tool, shown on the page's Subagents tab beside its Chats, by caller (a chat of the playground, or a lead
conversation, which works from its own folder), then by the message that led to them. All of it is read from the files
Claude Code keeps of each, `<session>/subagents/agent-<id>.jsonl` and `.meta.json`, never from the run's stream: the
stream gives a request's usage as it starts, so its output tokens are a fraction of the real ones, and it has nothing of
a subagent's own subagents. A chat's are its sessions' own; a lead's are linked by their id, as the lead starts them
(`PlaygroundAgent`; `jsw playground agent`, `POST playgrounds/<id>/agents/`), and one that edited files here unlinked is
offered, never counted. **Each dollar is counted once**: a chat's are inside its runs' `total_cost_usd` (a part of it,
never added), a lead's are in no run and are added to the playground's total. A fork's file starts with a copy of its
caller's conversation, left out. A row's **context** is its last request's size (input, cache read and written), now or at
its end, out of its last model's window (Settings → Prices); its **tokens** are all its requests' added up, cache reads
most of them, so the four parts are a hover or a focus away. A caller's block says the caller's **own** context (a chat's
as its header does, a lead's from its transcript) and the **sum** of its subagents' tokens; it opens and closes by its
header (`subagentBlocks.ts`: the newest and those at work open at first, then as the reader left it in that browser, never
moved by an update). While a linked one works, a message, Convert to issue and Discard are refused with the
reason, and go on with `anyway: true` (never with `little_room: true`, which the page sends by itself in a chat whose room
it said is little); one whose session died (Claude Code's `~/.claude/sessions/`, or a file silent for
an hour) is `lost` and holds nothing back. Their files make no events, so the page polls while one works. The
conversations' sync hard-links the shown ones' files under `conversations/<slug>/subagents/`, since Claude Code deletes
old transcripts. After Convert they stay with the row, read only, on the issue view beside the chat. The chat's rules
(`RULES`) tell Claude when to use subagents.

**Subagents that never finished** (backlog 1024, `core/run_subagents.py`, the one place that says how a run's subagents
stand, for every kind of run): one the plan's usage limit stopped is `limit`, told by Claude Code's own last line in its
transcript (`apiError` `usage_limit_reached`; its meta file calls it finished all the same), never `failed`; a message to
its id wakes it, and it is Resumed on its one row until it ends. A run's end and a turn's card name those that stopped or
failed in it and haven't finished since (`unfinished_subagents`: `GET runs/<id>/`, a chat's turns, `jsw run show`, `jsw
playground chat`), computed at each read, nothing kept. A resume after the limit lists every one of the session's that the
limit stopped, by description and agent id, and asks for each to be resumed with SendMessage, or started again when that is
refused (`run_again.resume_note`), and those cut off with the run as its process ended. Where only the subagents stopped and the
run went on, one press sends the session the same request as its next message (`POST projects/<slug>/runs/<id>/subagents/resume/`:
a chat's next turn, another run's revision). Nothing wakes by itself. Whether another subagent did a stopped one's work under
another id can't be known: it stays listed, and the session says in its report what it did about each.

**Pictures in the chat** (backlog 917): the composer takes up to five images (PNG, JPEG, GIF, WebP, told by their
bytes; 10 MB each), pasted, dropped or picked, and sends them in the message's own request (`multipart/form-data`,
`images` parts), all or nothing. They go into the file store (`StoredFile`, `core/files.py`), the message their
caption, and the turn's run points at them (`Run.files`). Its prompt names each one's path under the data root, which
claude opens with Read: an allowed tool with no path rule, so no card, and it tells a picture by the extension, which
the store takes from the bytes. The chat's read gives each turn's `files`, served by
`GET playgrounds/<id>/chat/files/<file>/` to whoever may read the chat. They belong to this station: an instance's
copied rows have no bytes, and read `missing`.

**The chat beside the running app** (backlog 918, idea 57): a Chrome extension (`frontend/extension/`; its README is how
to load it, what it may see and why) puts a button on a playground's own app and opens Chrome's side panel there with the
chat. One chat: the panel frames our own page, `/projects/<slug>/playgrounds/<id>/chat`, `PlaygroundChat` with no shell.
With a message go the page's address and a picked element, as words after it (`src/lib/extension.ts` `withPage`: the
page's content, quoted, cut short), and a cropped screenshot, as any picture; so the server and the turn know nothing of
the extension. It finds a tab's playground by its server among `GET active/`'s `playgrounds` and their `urls`. In that
frame the browser sends our cookies but hides them from the page, so `auth/session/` also says the CSRF token
(`csrf_token`), which `api/client.ts` reads there before each write (any page's first write too: the answer names the CSRF cookie,
`csrf_cookie`, each installation's own); the app lets only itself and the extension frame it.

**Convert to issue** (Promote to issue; JSW-123, `core/convert.py`; idea 30 Q2): the playground's page's Convert to
issue (`POST projects/<slug>/instances/<id>/convert/ {note?}`, the `plan` scope) queues a `convert` run: the assigner's
playground mode (`/jira-sdlc:jira-task-assigner`, its note's first line `mode=playground-to-issue`, the rest what the
session was asked, context only; the plugin's `_shared/playground-to-issue.md`, JSW-121) in the playground's worktree.
It holds the worktree as an issue's runs hold theirs (one at a time there, no Discard meanwhile), is refused on an
instance as the assigner is (it creates a Jira issue), takes the assigner's seat's profile, and asks and asks
permission as cards like any run. The plugin does the work: one issue for what the diff does, the branches renamed
in place (`repos.sh to-issue`) and pushed, the PRs open, the issue in review. The run ends on its marker
(`convert-markers`): `CONVERTED <KEY> <PR urls>` gives the run its `issue_key` and PRs, and its end moves the row
(`convert.adopt`, before any read back): in one transaction, under the project's lock the instances sync takes, the
`Instance` becomes the issue's (`kind` `issue`, `issue_key`, the branch its worktree reads now) and
`instance.converted` is emitted. A sync before it sees the path held by the playground and makes no row; a sync after
reads it as the issue's own row (matched by real path too), and one whose git read predates the rename keeps it while
its worktree is there and git still reads it on `playground/<name>` (once git reads another branch that names no
issue, it is gone as any issue row's); so no second row ever appears at the path. A run whose end the app missed is adopted by the
next sync (`convert.pending`). `NOT CONVERTED: <reason>`, a failure, a stop or no marker leave the playground as it
was, and its page says why, with **Continue**, which carries the same conversion on in its session, and **Start over**,
which warns that it may create a second Jira issue (backlog 935; a run stopped by hand, or one with no session, can only
be started over). The page follows the playground's newest conversion, whoever started it (backlog 783). Once converted, the playground's page opens the issue view (JSW-23): its stack, its runs
(the convert run is the run that made the issue, beside the assigner's), its PRs; the reviewer and the landing take it
unchanged. Wherever the app reads the run that made an issue, a convert run counts as its assigner run
(`convert.MAKER_KINDS`): the review screen (its Description tab and approval), the timeline (a hub's or a station's
convert run is the issue's plan), and the issue's stages, where it also stands for the executor's first run, since the
work came first: approval skipped, the reviewer next, a review asking for changes making the executor's revision next.
Its runs are acted on with `plan`, as the assigner's (`setup_views.RUN_SCOPE`): the lead answers its cards, cancels it
and replies to it. A playground renamed from a terminal (the CLI conversion) stays a playground row here: Convert's run ends
`NOT CONVERTED` on it (it isn't on `playground/<name>` any more).

## 8. Onboarding (replaces running `jst-install` by hand)

A project's page has a **Setup tab**: `jst-install`'s four sections as an
ordered list, each with its state, and (for the steps an agent does) its run and
live conversation. Modelled on ControlFreak's space setup (register → survey →
commands → stack → trial → grant; `core/repo_registration.py` there is the
registration to copy).

### Slice 1 (built 2026-11-24)

1. **Register a project** (Projects page, staff session): a path on this
   machine. The server inspects it read-only (git never runs the repo's hooks or
   fsmonitor, as ControlFreak's `inspect_repo`): the main checkout's top level
   (a linked worktree is refused), origin, branches, members from
   `.gitmodules`, when `.jst/` exists, `PROJECT_KEY` and the four statuses from
   `.jst/jira-sdlc-tools.env`, and the members and the base and production
   branch from `stack.d/stack.conf` (JSW-148, JSW-151). It
   proposes slug, name and key; on confirm the Project row is created and the
   git, Jira and conversation syncs run for it. A path already registered is
   refused.
2. **Team config** (`.jst/jira-sdlc-tools.env`, committed, secret-free): a form
   the app writes directly, as `jst-install` does. A project with no `.jst/`
   gets it from the plugin's own templates (`skills/_shared/templates/`), with
   `.jst/.gitignore` covering the local file. **The branches and the members are
   not in it** (JSW-148, JSW-151): a repo's base and production branch, and a
   workspace's members, are its own `stack.d/stack.conf`'s (`BASE_BRANCH`,
   `PRODUCTION_BRANCH`, `MEMBERS`: stack contract 4), written by the stack
   plugin's `/stack:survey` (the Stack tab), read by the plugin's scripts and by
   `core/stack_conf.py` (`core/stack_branches.py` its branch view) with the same
   rules and messages (the stack plugin's `contracts/stack-conf.txt` cases), with
   no fallback: the `.jst/` keys that held them (`DEFAULT_BASE_BRANCH`,
   `PRODUCTION_BRANCH`, `JST_MEMBERS`) are retired. The form shows them
   read-only, or, when the file records none, a notice with the reader's reason
   and a link to the Stack tab. A member's branches are its own
   `stack.d/stack.conf`'s. A workspace whose `./stack` hands its instances to a
   member's has no `stack.d/resources.conf` of its own: the Resources page and
   the instances read the one member's (`core.resources.conf_path`).
3. **Secrets** (`.jst/jira-sdlc-tools.local.env`): the write-only form
   (principle 5) for the three Jira role tokens, `GITHUB_PAT_TOKEN`,
   `WORKTREES_DIR` and `JIRA_ACCOUNT_URL`. Writing one key keeps the others, so
   the server parses the file in memory; it only ever reports *which* keys are
   set (non-empty), never a value, and never logs one. File mode `0600`.
4. **The checklist is statuscheck**, run by the app through the plugin
   (`JSW_PLUGIN_ROOT`, `statuscheck.sh --role <role>` in the project's main
   checkout) and shown as its table, rows grouped into the four sections, its
   remedies under the FAIL rows. **It needs a statuscheck from JST-331 on**
   (plugin `development` at `f8f30ed` or later): before it, every run logged the
   machine's `gh` out and in with the project's PAT. The installed 0.9.4 in
   `~/.claude/plugins/cache/` is older: never point `JSW_PLUGIN_ROOT` there.
   Safe to run on a schedule now; not scheduled in slice 1 (a button on the
   Setup tab, and once after registration).

**As built**, and where it differs from the plan above:

- **Code**: `core/registration.py` (ControlFreak's `inspect_repo`, copied),
  `core/jst_config.py` (both env files), `core/statuscheck.py` (run, parse, group),
  `core/setup_views.py` (the API, as actions on `/projects/`), `core/safe_git.py`;
  `pipeline/setup.py`; the frontend's `views/projects/` (`RegisterProjectDialog`,
  `SetupTab` and its `SetupChecklist`, `TeamConfigForm`, `SecretsForm`) and
  `views/auth/` (the sign-in screen and the header's account menu, copied from ControlFreak:
  every write needs the staff session).
- **The env grammar is the plugin's**: `NAME = value`, the last line wins, `PROJECT_KEY`
  also spelled `PROJECT-KEY`; values are written unquoted (`jira.sh` doesn't strip quotes).
  A write changes the value in place, keeping the line's spelling, spacing and every
  comment, and drops earlier duplicates.
- **The plugin has no team-config template** (`skills/_shared/templates/` holds only the
  local one): the app writes `jira-sdlc-tools.env` from the form, under a one-line header.
  A missing local file starts from the plugin's `.local.env.example`, so its comments
  explain each key to whoever opens it.
- **Secrets: the three role emails too.** `jira.sh` needs each role's email and token, so
  the form has nine keys. A key is reported `set`, `unset`, or `placeholder` (still the
  template's value). The file is written `0600`, only after `.jst/.gitignore` ignores it
  (checked with `git check-ignore`), and never while git tracks it. The form says when an
  existing file is wider than `0600` (every imported project's is `0664`).
- **The project's config fields mirror the team file**: on registration, after a write,
  and on every git sync. A typed Jira key is kept only while there is no file.
- **Credential profiles (JSW-37).** A machine holds one profile per organization, outside
  every repo: the three role pairs, `GITHUB_PAT_TOKEN` and `PROFILE_GITHUB_OWNERS`. A project
  names one (`JST_CREDENTIALS` in its team file) instead of carrying its own tokens; the
  plugin's one reader (`_jst_config.sh`) decides the source per group, never per key, and
  checks the owners. The app writes profiles (`core/credential_profiles.py`, Settings →
  Credential profiles, staff), shows each project's source from statuscheck's `credentials`
  row, offers the profiles for a project's GitHub owner on its Setup tab (naming one also
  takes the group out of its local file), and reruns the checks of every project using a
  profile after a change. The Jira site (`JIRA_ACCOUNT_URL`) is the team file's: the project's,
  not an account's.
- **Checks run in Dagster**: the `setup_queue` sensor (every 5 s) launches a
  `statuscheck` run per queued `StatusCheck`, and a `sync_project` run (git, Jira,
  conversations) for a registered project never synced. A check that Dagster never took, or
  that stopped heartbeating, counts as lost and may be replaced (`core/liveness.py`). A check is `failed` only when no role
  printed a table; FAIL rows are the worklist. `JIRA_ACCOUNT_URL`'s row sets the
  project's Jira site.
- **The checklist groups rows by jst-install's row map** (its "Verification" table), with
  `jira_auth` / `jira_project` once per role. Section 4 is each role's outcome. Rows about
  running an issue (`branch`, `issue_key`, `current_pr`, …) sit apart, and a row the map
  doesn't name goes under "Other rows" instead of being dropped. Remedies end with
  "run the checks again from the Setup tab" (`STATUSCHECK_RERUN`).
- **Reading the board** (jst-install 3b, `core/jira_board.py`): "Read from Jira" in the team
  config lists the projects the read credential sees (`/project/search`, paged) and the chosen
  one's statuses across its issue types, with their category (`/project/<KEY>/statuses`), through
  `jira.sh` as the executor. They are suggestions ordered by the documented default and its
  category; nothing is picked for the reader. Once the board is read, a key or a status it
  doesn't have can't be saved. When Jira can't be read, the fields stay free text.
- **Steps the app does once asked** (`SetupAction`, `core/setup_actions.py`, the `setup_action`
  Dagster job from the same sensor): each asks in a dialog first, records what was confirmed
  (`params`) and what happened, step by step (`results`).
  - **The base branch** (2b), offered while the base branch `stack.d/stack.conf` records is missing
    here or on origin (as last fetched); refused, naming `/stack:survey`, while it records none. Unlike jst-install's `git switch -c` it never moves the main
    checkout: `git branch <base> <production>`, then `git push --set-upstream`; when origin
    has the branch already, it is fetched and tracked instead. The push is a plain one: the
    repository's pre-push hook runs, credentials are the machine's, no prompt
    (`GIT_TERMINAL_PROMPT=0`, no terminal).
  - **The workflow trial** (3d): a scratch issue (`Task`, else the first standard type) is
    created as the assigner, moved to each configured status as the executor (`already` when
    it is there, `not_offered` on `jira.sh`'s exit 8: a fact about the board), deleted as the
    assigner, and its deletion verified (a 404). Its key is saved the moment it exists; a run
    that can't delete it fails naming it ("still on the board: delete it by hand").

### Later slices

Designed in [onboarding.md](onboarding.md) (2026-11-24): slices 2–6.

| Step | How | Gate |
| -- | -- | -- |
| Survey | the stack plugin's `/stack:survey` (JSW-132) writes `stack.d/STACK.md` and `stack.d/stack.conf` (JSW-151: the members and branches): project type (repo layout + run pattern), the members, components, resources in the main checkout / another checkout (instance N), a diagram, on the local branch `stack/survey` | the app delivers the branch (`repos.sh deliver`): its PR to `development`, merged by you |
| Stack | the stack plugin's `/stack:build` writes `./stack` + `stack.d/` against the stack contract on `stack/build`; resources checked across projects (§7) | the trial runs every verb, then the app delivers the branch: its PR, merged by you. A trial still failing is a failed run, its branch kept, undelivered |
| Release | the stack plugin's `/stack:release` (JSW-143) writes the release workflows (the generic pair, a workspace's `release-all.yml`) and the release decisions (`stack.d/stack.conf`'s `RELEASE_BUMP`, `RELEASE_MEMBERS`; `stack.d/STACK.md`'s Release section, the why) on `stack/release`; the project's releases shown read-only beside it (`core.releases`: each repo's latest `vX.Y.Z`, the members a workspace release pinned) | the app delivers the branch: its PR, merged by you. Releasing itself stays on GitHub (Actions → Cut release, Release all) |

An already-onboarded project (`.jst/` present) lands on the checklist directly,
like ControlFreak's "kept earlier init". `jst-install` stays as the CLI path for
people without the app; the survey and stack skills are useful without it too.

## 9. Import from the GitHub Web Viewer

One-time, from the viewer's committed export (`src/data/projects/<slug>/*.json`:
`project`, `history`, `jira-tasks`, `conversations`) plus the raw transcript
copies under `data/conversations/<slug>/…` (gitignored there; 2.3 GB for 11
projects on 2026-11-24, so moved or hard-linked into this app's data folder,
not duplicated). The export is 4.3 MB of JSON for 10 projects.
After the import, the sync jobs keep everything current; the old import
scripts are not ported.

**Built** (`manage.py import_viewer`, 2026-11-24): every count matches the
viewer's database (3,596 commits, 996 issues, 2,724 status changes, 1,159
conversations, 743 session costs); transcripts are hard links (no second copy).
Two things to know: the export's `sha` is the short hash, its `id` the full
one (stored as `Commit.sha`); and Muse's 27 conversations live in the same
`Conversation` table as Claude's, so the dashboard's conversation and token
figures include them (the viewer's left them out: 1,132 → 1,159 here).

## 10. Ports and resources

`stack.d/resources.conf`:

```
NAME_PREFIX=jsw
DB_PORT=53190
API_PORT=8590
DAGSTER_PORT=8690
FRONTEND_PORT=8790
SUBNET=10.231.0.0/16
ISSUE_RANGE=16-31
PLAYGROUND_RANGE=8-15
JOB_RANGE=4-7
TRIAL_RANGE=2-3
PORT_BASE=23000
PORT_COUNT=128
PORTS_PER_INSTANCE=4
```

All free on 2026-11-24 (`ss -ltn`, docker networks, other projects'
`resources.conf`). The main checkout binds 127.0.0.1 at the four fixed ports;
a station's opt-in LAN bind (`JSW_LAN_BIND`, JSW-45) adds the API's port on
that address only.
Instance N binds 127.0.0.1 at `23000 + 4(N-1)` (api), `+1` (Dagster) and `+2`
(frontend), `+3` spare (the three long-running services rounded up to a power of two), named `i<N>.localhost`, so the
ranges 2-31 (the stack plugin's defaults since JSW-136; 64-239 and 3 ports each before) use 23004-23123 of the
128-port block 23000-23127. Its
Postgres is `10.231.N.20:5432` on its `10.231.N.0/24` network, with no host
port (JSW-30; before it, the services bound the network's gateway
`10.231.N.1` at the main checkout's ports). `stack.d/README.md` explains why a
name per instance is needed: cookies are scoped by host, not by port.

## 11. Build order

1. **Skeleton**: stack, models, project registry, the viewer import, the sync
   jobs, the overview dashboard and project pages (parity with the viewer).
   *Done:* stack, models, read API, overview API, import, git sync (Dagster,
   every 15 min), login; the frontend (overview, issues, projects, a
   project's Info / Commits / Jira / Conversations / Worktrees tabs) on
   ControlFreak's design system, plus `Sparkline`, `StackedChart`,
   `ShareBars` and a `series` palette token (the viewer's validated eight
   project colours); the syncs (below). *Next:* step 2.

### The syncs (built 2026-11-24)

| Dagster job | Schedule | What |
| -- | -- | -- |
| `sync_git` | every 15 min | commits, branches, worktrees, from `git` in the main checkout (`core/git_sync.py`) |
| `sync_jira` | every 15 min (:05) | issues updated since the last sync, less a day of overlap, with their status changelogs (`core/jira_sync.py`) |
| `sync_jira_full` | 03:30 daily | every issue; an issue Jira no longer returns is deleted |
| `sync_conversations` | every 15 min (:10) | new or grown Claude Code transcripts, profiled and hard-linked under `data/` (`core/conversation_sync.py`); then the Muse Code store (`core/muse_sync.py`) |
| `liveness` | every minute, skipped while one is in progress | the lost runs, ops, checks and setup actions finished (`core/liveness.py`, JSW-19); then what moves only there (JSW-68): asks past their time, a lost refresh request, resolutions, backlog requests, jobs, away grants past their end |

All of them run from the start (`DefaultScheduleStatus.RUNNING`), one of a kind at a time.

- **Jira goes through the plugin's own `jira.sh`** (`JSW_PLUGIN_ROOT`), run in the
  project's checkout, so it authenticates with that project's credentials and the
  app never reads them. Imported projects start incremental from their import date.
- **Where a project's transcripts are, without reading `.local.env`.** The main
  checkout's folder is the encoded `repo_path`; the worktree folders' prefix
  (from `WORKTREES_DIR`, which lives in `.local.env`) is learned from the parent
  folders of the project's git worktrees and from where its known conversations
  came from. **Not from `statuscheck.sh`**: it prints `WORKTREES_DIR`, but it logs
  the machine's `gh` session out whenever `GITHUB_PAT_TOKEN` is set, so a
  background job must never run it.
- **The profiler is the viewer's, ported** (`core/conversation_profile.py`), and
  checked against all 1,132 imported Claude records: every token, turn, tool and
  timing figure matches. One change on purpose: a line that isn't JSON is skipped,
  not the whole file (a live session ends in a half-written line).
- **Transcripts are kept**: Claude Code deletes old ones (most imported projects
  have none left on disk), so each is hard-linked into `data/conversations/`
  (a copy where a link can't be made) and its rows survive the source.
- **Two assistants, two shapes** (ControlFreak's structure, CFR-1): `Conversation`
  is a concrete parent with the figures both have; `ClaudeConversation` adds
  sidechain turns, `MuseConversation` reasoning tokens and a subagent's parent
  session (`ASSISTANT_FIELDS`, `specific()`; the API puts them under
  `assistant`). **`tokens_in` is uncached input on every row**: Muse's own
  `input_tokens` is the whole prompt, cached tokens included (verified on 6,078
  calls), so its profiler subtracts them. The viewer added the two and counted
  Muse's cache twice; migration 0004 corrected the 27 imported rows (113.0M →
  2.76M input).
- **Muse sessions are one store for every workspace**
  (`~/.local/share/muse/sessions/YYYY/MM/DD/<id>/session.jsonl`, subagents
  under `subagent/<id>/`); a session's workspace is in its first lines. The
  sweep is store-wide; `MuseSessionFile` remembers each file's workspace and
  owner by size and mtime, so an unchanged file is never opened again (1,513
  files: 6.7 s cold, 1.0 s warm). It finds sessions of removed worktrees too:
  140 records against the viewer's 27. Parity: the 27 imported records match
  the port field for field.

2. **Onboarding**: the Setup tab, steps 1–4 and 7 on statuscheck. *Slice 1 done*
   (§8: registration, team config, secrets, the checklist).
3. **Onboarding slices 2–3, in the plugin**: the survey and stack skills (since JSW-132 the stack plugin's),
   the trial, instance numbers (from the issue key until JSW-31; now the worktree's claim, [onboarding.md](onboarding.md) §5).
4. **Runs** (onboarding slice 4): `run_turn`, live transcript, chat turns, cancel,
   `permit_mcp`; setup runs are the first user.
5. **Instances** (onboarding slice 5): `instance_op`, the resource check, the
   instances page, the sweep. *Reordered 2026-11-24: runs before instances.*
   *5a built 2026-11-26 (JSW-6): the rows and the Instances tab, read only. 5b built 2026-11-26
   (JSW-7): start, stop and teardown from the tab. 5c built 2026-11-26 (JSW-8): the Resources page,
   the plugin's check of every project's resources.conf, clashes flagged. Wipe added 2026-11-26
   (JSW-14): an instance removed with its worktree, branch and home, gated on `repos.sh remove-check`.*
6. **Flow board**: playgrounds and issues together, next actions from the
   plugin's scripts, Promote to issue (needs JST-330).
   *Playgrounds built 2026-12-12 (JSW-122): New playground, its page, Start, Stop, Discard. Promote to issue built
   2026-12-12 (JSW-123): the page's Convert to issue runs the assigner's playground mode (JST-330, JSW-121) in its
   worktree, and on its marker the row becomes the issue's (§7). The board itself is still to come.*
7. **Decisions**: permission cards, a "running now" strip, notifications.

## 12. Decisions

| Date | Decision |
| -- | -- |
| 2026-11-24 | Rewrite on Django + Dagster, not on the viewer's Next.js; frontend from the boilerplate + ControlFreak's blocks |
| 2026-11-24 | Dagster is in: instances make a run a multi-step pipeline (§7) |
| 2026-11-24 | Import the viewer's history once (§9) |
| 2026-11-24 | Retroactive issues are a plugin feature: JST-330 |
| 2026-11-24 | Secrets: written from a write-only form |
| 2026-11-24 | Survey and stack steps: new skills in the plugin |
| 2026-11-24 | Login: one staff user, Django session auth |
| 2026-11-24 | Muse conversations: ControlFreak's two-shape model; input stored uncached for both assistants |
| 2026-11-24 | statuscheck becomes safe to run from the app: JST-331 (per-request `GH_TOKEN` through `gh.sh`), merged as plugin PR #300 |
| 2026-11-24 | Secrets: the server may parse `.local.env` in memory to write a key, and reports only which keys are set |
| 2026-11-28 | Credential profiles (JSW-37): one per organization, named by a project; the plugin's reader decides the source, the app writes the files and reads the source off statuscheck |
| 2026-11-24 | Slice 1's checklist is stored as `StatusCheck` rows (statuscheck's own output); `SetupStep` waits for the survey |
| 2026-11-24 | Statuscheck runs as a Dagster run launched by a sensor on queued rows, not inside the request |
| 2026-11-24 | jst-install 2b and 3d are `SetupAction` runs the human confirms first; 3b's lookups answer in the request (two read-only GETs) |
| 2026-11-24 | Onboarding slices 2–6 ([onboarding.md](onboarding.md)): survey and stack skills usable from a terminal first, the web runs the same skills headless; runs before instances |
| 2026-11-24 | A project's stack document is in `.jst/`; `./stack` + `stack.d/` at its root, contract v1 unchanged (CF's marker) |
| 2026-11-24 | An instance's number comes from the issue key; the app checks and records it. The executor starts the issue's instance in step 1; teardown stays the human's |
| 2026-11-24 | Setup outputs land as a branch + PR to `development` |
| 2026-12-13 | JSW-132: the survey and the stack are the stack plugin's `/stack:survey` and `/stack:build` (jira-sdlc's skills removed); the document is `stack.d/STACK.md`; the skills never push, the app delivers their branch with jira-sdlc's credentials (`repos.sh deliver`); a trial still failing after a run's fix rounds is a failed run (`STACK WRITTEN, TRIAL FAILED: <step> <branch>`) |
| 2026-12-16 | JSW-151: a repo's machine-read stack values are its `stack.d/stack.conf` (stack contract 4: `MEMBERS`, `BASE_BRANCH`, `PRODUCTION_BRANCH`, `RELEASE_BUMP`, `RELEASE_MEMBERS`), read by `core/stack_conf.py` against the stack plugin's cases; `stack.d/STACK.md` is for people only; `.jst/`'s `JST_MEMBERS` retired (the team-config form shows the members read-only); a workspace's `resources.conf` is its one member's |
| 2026-12-15 | JSW-143: the Stack tab's third step, Release (`/stack:release`, marker `RELEASE WRITTEN <branch>` / `RELEASE NOT WRITTEN: <reason>`, branch `stack/release` delivered as the other two), and the project's releases read-only (`GET projects/<slug>/setup/releases/`, from local tags; no start button: releasing needs a token that may run workflows) |
| 2026-11-26 | An issue's review (JSW-17) is read and written live in Jira; its approval is a comment marker, information only, never a gate; the description is edited as Markdown through our own converter (no new dependency) |
| 2026-11-27 | The app merges (JSW-21): one landing at a time per project, through Dagster (`jsw/project`); what to merge is `repos.sh gate`'s; the gate's checks are shown before a merge, not enforced (gate deleted in JSW-93: the machine's answer since) |
| 2026-11-27 | Merged is what `repos.sh gate` last read (JSW-25): kept on the instance where the gate is read anyway, so an issue merged by hand on GitHub isn't offered Merge; an assigner run's issues are the ones Jira says it created during the run (gate deleted in JSW-93: the machine's answer since) |
| 2026-11-27 | ~~An instance's app acts only on its own worktree (JSW-29, §7)~~ **Superseded by JSW-126**: marked by `JSW_INSTANCE` in its env file, never by `JSW_MAIN_CHECKOUT` or the bind address |
| 2026-12-12 | An instance's app never writes to the real world (JSW-126, §7): one refusal for every outside write, the instance's own worktree and issue included (its path test let JSW-119's QA instance approve real heads); its Dagster defines only the syncs; the banner and every refusal name the station and link the main app, both from the main checkout's settings via `./stack`, never the copied database |
| 2026-11-27 | An issue's work is found by its key (JSW-23): the issue view and Active read it with or without an instance; the project's Instances tab and review screen stay, until a later change retires them |
| 2026-11-27 | An instance's number is the worktree's claim, never recomputed from the key (JSW-31, superseding 2026-11-24's): the plugin's instance helper picked it (the key's hash when free), every row, op and hook read it back; the `shares_n` conflict is gone. *Since JSW-133 `./stack` takes it itself (`--instance auto`, the lowest free N of the kind's range) and the owner file is the record* |
| 2026-11-28 | A merge conflict pauses the issue (JSW-32): the pause is `repos.sh gate`'s `phase=conflict`, never the app's reading of `repos.sh conflicts`' rows; every path to a review, a landing or a Merge refuses while it reads so, executor runs excepted; pairwise conflicts are warnings (gate deleted in JSW-93: the machine's answer since) |
| 2026-11-28 | Out of the pause (JSW-33): the agent (the executor's resolve mode) or a hand resolution, then always the resolution review before anything resumes; grants (a project default, overridden per issue either way) answer the pause's question, sensitive paths always ask; a landing that meets a conflict pauses rather than fails, and resumes as a new landing; an approval covers only the branch tips its run ended on |
| 2026-11-28 | Resolve it myself (JSW-34): a three-way merge screen in the app, which merges, commits and pushes in the worktree with the plugin's `sync` and `push`; the pause lifts only when the gate stops reading `conflict`, then the resolution review runs; a screen session holds the worktree until it is saved or abandoned; the editor waits for the user's approval of a dependency (gate deleted in JSW-93: the machine's answer since) |
| 2026-11-28 | Fewer asks, never fewer humans (JSW-38): a project's allowed tools are rules in Claude Code's own syntax, checked when set and passed through; "allow for this run" and "allow for this project" on a permission card; the automatic allow is decided on the server (`asks.file_ask`), never in the agent's process, recorded with the rule a human set; questions always reach the human. Bash is allowed once or for a run by its exact string, never by a project rule or a prefix (prefix rules leak), our own commands excepted. A follow-up shows resume or fresh with each one's API-equivalent estimate from the run's own tokens, prices a staff table |
| 2026-11-28 | The outbox is a contract (JSW-42): `docs/events.md` lists every type at `EVENTS_VERSION`, a test fails on an undocumented one; the wait is pushed (`NOTIFY` in `emit`'s transaction, `LISTEN` on a reader's own connection); `events/stream` and a run's `runs/<id>/stream` are server-sent events from plain Django views, a thread each on `runserver` (no new service or dependency); the UI polls only while its stream is down; sync heartbeats are hidden unless asked for. One connection per tab (a browser's six per host): the tab's stream carries its run panels' lines (`runs=`), and closes while the tab is hidden, resuming from its last id |
| 2026-11-28 | A usage-limit stop is `failed` with `outcome` `limit_stopped`, not a status of its own (JSW-47): every reader that knows a run ended (`jsw wait`, `REVISABLE`, liveness, the backlog's and the resolutions' run-ended paths) keeps working, and the ones that judge it read the outcome. A run's live activity is read from its stream file on the heartbeat (the throttle), never from a pipe, and its event is hidden from the outbox's readers unless asked for, so the plugin's `jsw` contract doesn't change |
| 2026-11-28 | The merge screen's editor is CodeMirror 6 (`@codemirror/state`, `view`, `commands`, `search`, `merge`; MIT), approved by the admin over Monaco (megabytes, two-way diff only, weak right-to-left) and plain text fields (no line numbers, no change marks). It is the screen's own (`views/projects/MergeCodeEditor.tsx`), not a design-system component, so it stays in the screen's lazy chunk: 4.36 → 111 kB gzip there, nothing in the main one |
| 2026-11-29 | Stations N0 (JSW-45, [stations.md](stations.md)): each station owns its rows, the hub reads it (copies by cursor come with N1), no shared database. The unit is a station: an entry point URL and a token. A PC station is reached on its LAN address by an opt-in second listener of the same API (not `0.0.0.0`, not an SSH tunnel); off loopback every request needs a token or a staff session, decided by one middleware for every URL from `REMOTE_ADDR` alone. A station token is an agent session of the role `station` (`read`, `sync`), with the agents' limits (12 h by default, 7 days at most); the hub says when it is close to expiry or expired and re-pairs it with a new code, the row kept. The token is a `0600` file in a `0700` `<config>/jira-sdlc/stations/` (an instance: its home's), never in the database, an answer, an event or a log |
| 2026-11-29 | A timeline is read, never recorded again (JSW-48): one server-side reader merges the rows and the outbox into entries, filtered and paged like the events API, rather than a table of its own or a merge in the browser; every entry is a stored row or event, and a step nothing records is absent. Where a step ran is one function (`timeline.station_of`, the hub) until the hub keeps other stations' runs (JSW-46, [stations.md](stations.md) N1) |
| 2026-11-29 | Stations N1 (JSW-46, [stations.md](stations.md)): the hub keeps read-only copies of each station's events and runs, pulled by cursor over the station's own outbox (`events/?after=&wait=`, its runs re-read at `runs/<id>/`), one transaction per page with the cursor, unique (station, origin id). One writer per row: only `core/station_sync.py` writes a copy (`CopyRefused` for any other write, the admin read only); acting on a station's run is a command to it (N3). A Dagster sensor runs one bounded pull per station (no new service, no new dependency). Stale after 2 minutes without an answer; a refused or expired token or a version mismatch stops the pull with its reason, no retry until a re-pair or a clean check. A station's issue is its own row on Active (its badge, "answer on pc2"), for a day after its last run ended; a copied run links to the station's UI when the hub knows its web address (its frontend stays on loopback). Removing a station deletes its copies |
| 2026-11-29 | An issue's stages are derived, never stored (JSW-57): computed on each read of the issue's work from what the app records (the timeline's entries, Run.qa, the gate's last phase, Jira's status), so no second lifecycle lives in Django; where the flow is in the landing comes from `repos.sh gate`'s phase, and a stage the app never recorded is `unknown`, never filled in (gate deleted in JSW-93: the machine's answer since) |
| 2026-11-30 | Teams, phase 1 (JSW-61, §6 *Teams*): a request's runs take their profiles from one team, chosen at Plan it and switched any time after (runs not yet queued take it). Teams are per station, since the subscription and models are; the built-in default is a model and an effort per role, not profile rows, so a station needs no seeded profiles; retiring a profile a team holds is refused (a gate, never a silent fallback). The per-project role defaults and the station's QA profile are gone, folded into one team per project by the migration (no station default marked: the user picks one); `landing` and `manager`, which no run read, dropped. Ticking another station at Plan it waits for N3 |
| 2026-12-01 | Stories in the app (JSW-73, §6 *Stories*): the story's page reads the plugin's `repos.sh plan`, kept on a `Story` row as last read (in the background, never on a GET), and steps on it are `StoryAction` rows run by Dagster; the order is Jira's Blocks links, edited in the app through `jira.sh`; a story lands from its own worktree through the landing queue under its own scope (`land-story`) and away box, so the Merge box never covers a whole story (`repos.sh plan` deleted in JSW-93: `repos.sh story` since JSW-92) |
| 2026-12-01 | Epics in the app (JSW-76, §6 *Epics*): the epic is Jira's Epic and its children are Jira's; the app keeps only typed links from an epic's key to its own things (an idea, an item, a request, a job, a ref), one row per link, a new kind a new value, never a field; done and left derived on each read from Jira's status category and each thing's own state; a new epic is made in Jira by the app as the assigner, never a Django-only epic |
| 2026-12-01 | Which page an issue opens is decided once (JSW-96, §6 *Epics*): the server gives each issue its kind (epic, story, issue) from the one rule (`stories_among`), the frontend maps it to a path in one helper, and no screen re-derives it from Jira's type; an Epic's issue view redirects to its epic page and the API refuses to approve an Epic, a gate rather than a hidden button |
| 2026-12-08 | The app on the story machine, round 1 (JSW-92, §6 *Stories*): `repos.sh next` kept per issue (`MachineAnswer`) and `repos.sh story` kept per story, both read by the instances' sync; deleted: the app's rule for what a story is (Jira Story with sub-tasks), `parse_plan` and the `plan` read, the edge editor's cycle walk and its branch-name check, landing's "has sub-tasks but isn't a story"; the pairwise conflict check compares single issues only (the plugin's D10). Still the app's, for the next rounds: QA sequencing and clearance, landing's approval rules, the `land()` rounds, the pause lifecycle |
| 2026-12-08 | The app on the story machine, round 2 (JSW-92): the story's QA sequencing and clearance read `repos.sh story`'s new fields (`qa_result`, one `plan=` line per plan of the round with its result; the plugin's contract `repos-story`), never its reason; deleted: the app's plan-file lookup per feature, its per-plan run matching and its clearance rule. Kept: `QA: owed` (JSW-115), which the machine can't see. The app queues the story's reviewer after QA and retries a failed Start. Still the app's, for the next round: landing's approval rules, the `land()` rounds, the pause lifecycle, which move together onto `repos.sh merge` (it needs an app route past `user.sh`, and a contract for its output) |
| 2026-12-08 | The app on the story machine, round 3 (JSW-92): the landing is `repos.sh merge` through its landing entry (`JSW_LANDING` and the landing's secret), which asks the app to confirm the landing before it reads anything (`GET landings/<id>/confirm/`: running, this issue's, the user's Merge or policy under the setting; never a session's or a run's call), the user's decision of 2026-12-08 ("Landing verified by app"; rejected: trusting `JSW_LANDING` alone, keeping the app's own merge). Deleted: landing's approval rules (verdict, executor run since, `Run.heads` moved, the land-check waits), the `land()` rounds over `repos.sh gate`, the lander and land-check calls, the landing pause and its resume. Kept: the queue, the grants, the CI wait (on merge's `ci=` field). Cutover (scope 4): landings left `paused` are cancelled (0057); an approval from before the `jsw/review` records (an app-side `Run.outcome` only, before JSW-87) is re-reviewed once, never read as a legacy v0: merge refuses it ("no jsw/review success covers … : review it first") and the next reviewer run records one, so nothing merges on an approval the machine can't see; the machine's `landing` state is never written into the gate's phases the app still keeps (`gate_phase`), so the old contract never carries its new meaning. Item 162 absorbed: "CI green" is the machine's `ci`, and the merge check's own CI read keeps runs per workflow and event |
| 2026-12-08 | The app on the story machine, round 4 (JSW-92), the user's decision "Same app-confirmed entry": one mechanism for every user-gated command the app triggers (merge, land, relink, confirm-fixes, dismiss, override, release-hold). A decision in the app (the story page's click, Merge, a merge by policy under the away box) is a row (`StoryAction`, `Landing`); its job makes a `UserEntry` (who, which command, which key, when, a secret) for each `repos.sh` call and hands it the id and secret alone; repos.sh's guard asks `GET entries/<id>/confirm/?key=&command=` before anything (contracts `user-entry`, `jsw-api` `entry-confirm`) and refuses an unknown, used, another key's or command's entry, a wrong secret, a session's, a run's or a conversation's call. The landing's round-3 entry (`JSW_LANDING`, `Landing.secret`, `GET landings/<id>/confirm/`) is now one case of it (migration 0058 drops the secret). The story page's commands are staff only (`POST stories/<KEY>/commands/`; an edge is a `relink`, so the app no longer writes Jira links and `story.edge_*` events are gone; the lead no longer edits edges). Also: the story page's QA section (findings with dismiss, confirm-fixes, Land without passing QA, every QA run), the project's story QA settings (`GET/PUT projects/<slug>/setup/story-qa/`, the team file's `JST_QA`, `JST_STORY_QA_ON_REFRESH`, `JST_STORY_QA_ROUNDS`, `JST_QA_HOLD_TTL`), and the issue-level conflict pause decided by the machine's `conflict` (read with every gate read), no longer by the gate's phase the app kept |
| 2026-12-08 | The app on the story machine, round 5 (JSW-92), the user's decisions on round 4's points. "Lead can edit": a story's dependencies are planning, so `jsw story KEY depends` (the `plan` scope: the lead's) is restored; the app writes Jira's Blocks link and refuses a cycle or a started feature, as before round 4, and the story page's click stays the `relink` command through the confirmed entry (checked by the same guard). "No backfill" (cutover, scope 4): a `jsw/qa` status only ever comes from a real QA run (or the user's override), never from the app's old clearance: a story in flight at the cutover runs its QA once more (none was in flight). Also: `repos.sh story`'s `hold=` line (contract `repos-story`) and the page's landing hold with its Release button |
| 2026-12-08 | The app on the story machine, the fix round after review run 571 (JSW-92): the app acts on the machine's answer, never a state list of its own. A story's `who=script` action (its QA worktree, `qa / cut / script`; its refresh) is an `advance` step; a feature merge cut (`execute`, no executor run yet) starts under the grant or Start; a landing keeps every merge call's PRs (base tips across the CI wait); an unknown read never replaces the last state read completely (`MachineAnswer.known`, migration 0059), so one failed read lifts no pause; a failed resolution records an attempt only; "Waiting on you: approved" is the machine's `merge` by the user. The user's decision "Yours accepts any": a merge by policy needs each open head's `jsw/review` approval to name a reviewer run of the app for the issue (`records.app_approval`); the user's own Merge and `user.sh merge` take any approval recorded on the heads |
| 2026-12-23 | A station simply ready ([stations.md](stations.md), [`stack.d/README.md`](../stack.d/README.md)): `./stack autostart` is a systemd user unit that updates, then starts, whatever the update said unless the database doesn't fit; the main database is backed up before every migrate. A station's token is traded for a new one a day into its life, both working until the new one is used, rather than a longer-lived one. "Ready" is worked out on the hub from what the station says of itself (`GET station/`), its code compared in the hub's own clones: other commits are a note, only another `api` or `events` a reason, since a station updates only as it starts. No command from the hub to a station |
| 2026-12-30 | A run reads its own saved output without a card (JSW-176, backlog item 1062), by the list in `core/own_output.py`, which the user saw and agreed to, without `jq`: it opens other files and has a language of its own. The app's answer rather than a setting: Claude Code guards everything under `~/.claude` and takes most forms of `sed` for an edit, whatever is allowed. This is no Bash prefix rule (2026-11-28's decision stands): the whole command is read, and the file looked at on the disk |
