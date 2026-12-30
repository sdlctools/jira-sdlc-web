# The event outbox: the contract

**EVENTS_VERSION: 1**

Every status change in the app is recorded as an event, in the same transaction as the change (`core.events.emit`,
called last in it). The outbox is the app's live feed: the web UI follows it to update every screen, and coding
assistants' sessions (`jsw`, JSW-43) follow it instead of polling the database. This file is the contract: the types,
their subject and their payload. `core/tests/test_events_doc.py` fails when the code emits a type this file doesn't
list, and when the version above isn't `core.events.EVENTS_VERSION`.

**Versioning.** Adding a type, or a key to a payload, is not a new version: a reader ignores what it doesn't know.
Renaming or removing a type, or a payload key, or changing a key's meaning, is version 2. Every events response says
its version in the `X-Events-Version` header, and `GET /status/version/` says it beside the API's own
(`{"api", "events"}`, `core/version.py`): `jsw` checks both before every call (JSW-43).

## An event

| field | what |
| -- | -- |
| `id` | its id: commit-ordered (an advisory lock makes emitting transactions commit in id order), so a reader at "after N" never skips one that became visible late |
| `type` | `<family>.<what>`, below |
| `project`, `project_slug` | the project it belongs to (its id, its slug); null for none (a worker profile, the prices) |
| `issue_key` | the issue it is about: its subject's (a run, an instance, a landing, a resolution, a grant, a tool rule), its instance's (an op), its run's (an ask), else the payload's `key`; `""` for none |
| `subject_type`, `subject_id` | the row that changed: its model and id (`Run`, `12`) |
| `payload` | what changed, by type below; `by` is who did it (a staff user's name, or the app's own part: `registration`, `assigner`, `hand`) |
| `created` | when (ISO 8601, UTC) |

## Reading it

| endpoint | what |
| -- | -- |
| `GET /api/v1/events/` | the events in id order, paginated (`limit`, `offset`, as the rest of the API) |
| `GET /api/v1/events/?wait=N` | 0–60 s: holds the answer until one matches, or N seconds pass (then an empty page). It wakes on `LISTEN jsw_events`, so it answers within a moment of the event's commit, from any process |
| `GET /api/v1/events/stream/` | the same events as server-sent events (below) |

Filters, on all three (all optional, combined with *and*):

| parameter | matches |
| -- | -- |
| `after=<id>` | events after this id: a reader's cursor is the last id it read |
| `project=<slug>` | the project's |
| `issue=<KEY>` | the issue's (`issue_key`) |
| `subject=<Type>:<id>` | one row's (`subject=Run:12`) |
| `types=<a,b,…>` | a comma list of types (`run.finished`) and prefixes (`run.*`: every `run.` type; `run.*` is not `setup_run.*`) |
| `include=sync` | also the syncs' heartbeats (`project.*_synced`, about 90% of the outbox), left out otherwise |
| `include=activity` | also the live runs' activity (`run.activity`, `setup_run.activity`, JSW-47: one per heartbeat per live run at most), left out otherwise, so a reader of `run.*` (`jsw wait`) wakes on a run's changes of state, not on its beats. Both: `include=sync,activity` |

A bad filter is a 400 naming the parameter. An agent's bearer token (JSW-41) is checked as on every endpoint: one that
opens no live session is a 401; none reads as before.

**The stream** (`events/stream/`): `Content-Type: text/event-stream`. It opens with `event: ready`, `id: <its cursor>`
and `data: {after, version}`, so a drop before the first event resumes from there, not from now. Each event is one
message, `id: <event id>` and `data: <the event, as above, in JSON>`, with no `event:` field (an EventSource's
`message`). It starts after `after`, or after the `Last-Event-ID` header (an EventSource's reconnect sends it, so a
reconnect resumes with nothing lost), or, with neither, from now (the newest event's id). A comment line
(`: heartbeat`) comes every 15 s while nothing matches; `retry: 3000` asks EventSource to reconnect after 3 s. One
server thread per open stream, which holds a database connection only while it reads (its `LISTEN` one aside): fine on
localhost. The web UI opens one per tab, and none while the tab is hidden (a browser has about six connections per
host over HTTP/1.1); once visible again it resumes from its last id.

**Run lines on the same stream**: `runs=<run id>:<after line>,…` (at most 20) adds those runs' transcript lines:
`event: line` with `{run, line, offset, entries}`, then once the run has ended and its file is read, `event: run_end`
with `{run, status, line, offset}` (`status` `gone` for a run that doesn't exist). These carry no `id:`: the cursor
stays the outbox's, and a reader resumes a run from the last line it read. This is how the web UI's run panels follow
a run without a connection of their own.

**A run's own stream**, for a reader of one run (`jsw`): a run's transcript lines would be too many for the outbox.
`GET /api/v1/runs/<id>/stream/?after=<line>` opens with `id: <after>` and tails the run's `stream.jsonl`: each line
that gives transcript entries is `id: <line number>` (from 1) and
`data: {line, offset, entries}` (`offset` the byte after the line); once the run has ended and its file is read to the
end, `event: end` with `{status, line, offset}`, and the stream closes. `GET /api/v1/runs/<id>/` is the run with what
its end kept: `outcome`, `marker`, `report` (its final result text), `prs` (`[{url, slug, number}]`, the PRs its
report lists), `cost_usd`, `own_cost_usd`, `usage`, `issue_keys`, `asks`.

**A run's activity and its limit stop** (JSW-47), on every run's JSON (`runs/<id>/`, the panels', `active/`'s
`latest_run`): `activity` (`{at, tool, turns, context, model, window, share, cost_usd}`, as `run.activity` below; `{}`
before its first line), `last_line_at` (when its stream last grew), `quiet_min` (a running run's stream quiet for `quiet_after_min`
minutes, `JSW_RUN_QUIET_MIN`, default 10: how long; null otherwise, and while it waits on a card: waiting on you is not
quiet), `limit` (`{window, resets_at}` when it stopped on the usage limit, else null), `resumable`, `not_before` (a
queued resume's: it doesn't start before then), `started` and `context_levels` (Active's time and context columns; no
`context_levels` on a station's copy) and `limit_resume` (it resumes a run stopped on the limit). `go_on` (JSW-177,
`core/go_on.py`): how an ended run goes on, null while it is queued or running: `{from, how, refused}`, the run whose
conversation it is (null: none has one), `resume` (it stopped on the usage limit), `continue` (it stopped short), `changes` (it
finished) or `start` (no conversation), and why it can't now ("" when it can); `revisable` and `resumable` are worked out from
it. `ended_long_ago`: null, or, when the conversation that goes on ended more than a day ago, `{ended, days, issue_done,
request_failed}` (its issue's key when that is Done, its backlog request's id when that had failed): the page asks once before
it goes on, `jsw run resume` says it. `continues`: it carries on the run it revises, which had stopped short; `cancelled_by`: who stopped it. Unmeasured
is null, never 0: `context` before any request, `cost_usd` without the model's prices.

**A run's numbers for its row** (JSW-58), on the same JSON: `summary`, an ended run's `{turns, context, window, window_source, share, totals}` (`totals` each model's `input`, `cache_read`, `cache_write_5m`, `cache_write_1h`,
`output`; `window` the one Claude Code reported at its end, `window_source` `reported`, else its model's row on
Settings → Prices, `model`, else null and `""`; null while it runs, or when its stream held no request),
`context_levels` (`{warn, high}`, percent of the run's own `context_limit`, Settings → Prices), `context_warned` (`""`, `warn` or `high`:
the `run.context_high` it was sent), `station` (this station's name) and `prs` (the PRs its report lists, as
`runs/<id>/` has them). A station's copy (JSW-46) keeps its `summary`.

**A run's limits** (`core/run_limits.py`), on the same JSON: `time_limit_min` (after how many minutes of work one notice is
given; null: none), `notice_at` (when: later by what a card held it, `held_s` seconds), `over_time` (`{limit_min, worked_min}`
of a running run past it, else null) and `context_limit` (how many tokens its conversation may hold before it is told to
stop; null: its kind has no such limit). `context_stop` (`core/context_limit.py`): `{at, context, limit}` once it was told
of its limit, and `by` once it ended there (`run`: it reported what is left; `app`: it was ended first); null: never.
`room` of an ended run: whether its session has room for another round (`{context, limit, state}`, `state` `enough`,
`little` or `none`).

## The types

### Runs: the plugin's skills, run headless

A run of the executor, the reviewer, QA (JSW-51) or the assigner is `run.*`; a Setup tab step's (the stack plugin's `/stack:survey`, `/stack:build`, JSW-132, `/stack:release`, JSW-143) is
`setup_run.*`, with the same payloads. The subject is the `Run`.

| type | subject | payload |
| -- | -- | -- |
| `run.queued` | Run | `kind`, `by`, `revises` (the run it resumes, or null), `key` (its issue), `profile` (its worker profile's name, or null), `team` (JSW-61: the team it took its profile from, `built-in`, or null when a profile was picked for it), `agent_session` (JSW-111: the id of the agent session it is for, `Run.agent_session`, or null) and `by_agent_session` (the agent session that queued it, or null: a staff session, the app); the two differ when it is queued on that session's behalf (a revision or a resume of its run asked by someone else, its executor's QA run) |
| `run.started` | Run | `session_id`, `time_limit_min` (after how many minutes of work one notice is given, null: none; it never stops the run), `context_limit` (how many tokens its conversation may hold, null: no limit); a change of either counts at once |
| `run.queued` (a resume) | Run | as above, and `resume: true` when it resumes a run stopped on the usage limit; `not_before` (ISO 8601) when it waits for the reset (JSW-47); `now: true` when "Resume now" queued it (JSW-65: `by` is who pressed it) |
| `run.queued` (a job of version 2's agent) | Run | as above, `kind` `task`, and `machine_job` (its job's id), `task` (its `JobTask`'s) and `role`; `resume: true` or `lost_resume: true` when it carries on one that stopped for a mechanical reason |
| `run.activity` | Run | left out unless `include=activity` (JSW-47). What the stream last showed, emitted on a heartbeat (every 10 s at most) when it changed: `at` (when the stream last grew, ISO 8601), `tool` (the main session's last tool call: its name and its `description`, `Bash: Run the suite`; `""` before one), `turns` (its requests so far), `context` (the last request's input + cache read + cache write; null before one), `model` (the last request's, as the stream names it; `""` before one), `window` (that model's context window from Settings → Prices, a `[1m]` suffix stripped; null when unknown), `share` (`context` / `window`, 0–1; null when either is unknown, never a guess; JSW-58), `limit` (how many tokens it may hold before it is told to stop; null: no limit), `cost_usd` (its tokens at its model's prices; null without prices). No transcript text beyond the tool's name and description |
| `run.context_high` | Run | never left out (JSW-58), so `jsw wait` wakes on it in every form: a live run's context first reached a warning level of its own limit, once per level per run (kept on the run as `context_warned`, so a restarted heartbeat doesn't warn twice; a beat past both levels warns `high` only). `key`, `level` (`warn`, at `CostSetting.context_warn_pct`, default 90: little room is left for a follow-up of it; `high`, at `context_high_pct`, default 97: it is about to stop), `threshold` (that percent), `context`, `limit`, `window`, `share` (of the window, 0–1). A change of its limit (Setup) counts at once, for this run too |
| `run.context_limit` | Run | never left out: a live run's conversation reached its limit, and it was told to finish its step, commit and report, once. `key`, `context`, `limit` |
| `run.over_time` | Run | never left out: a live run has worked longer than its kind's minutes (what a card held it left out). A notice: nothing stops it. Once per run, and a second time only if it goes quiet after the first. `key`, `limit_min`, `worked_min`, `doing` (its last tool call: name and description, "" before one), `waiting` (it waits on a card), `quiet_min` (for how long its stream has shown nothing, null: it isn't quiet), `again` (the second one) |
| `run.finished` | Run | `status` (`done` / `failed` / `cancelled`), then either `outcome` and `pr_url` (it ended on its own; `outcome` `limit_stopped` with `failed` when it stopped on the usage limit, JSW-47; `context_limit` with `failed` when it reached its context limit: an interruption, its report says what is left), or `error` (it broke after its claim; `lost: true` and `killed` when `core.liveness` found it lost; `copied: true` when an instance's copied database held it live). An assigner run's `outcome` is final here (JSW-144: `planned`, `unmarked`, `no_issues` or `asked`): its end reads its issues from Jira before the row is saved, so the run read right after it (`jsw run show`) has its `issue_keys` and `keys_kept_at`, and its backlog request moves on before the read-back syncs. Jira unreadable then: `outcome` empty, `keys_kept_at` null and the run's `error` says its issues couldn't be read; they are kept later (`after_run`, the backlog's catch-up, `jsw run relink`), with no second `run.finished`. A run that ended with its worker gone (the database was down just then) has the same event, written by the liveness sweep from its stream, up to two minutes after the database is back: it isn't `lost` |
| `run.limit_stopped` | Run | right after its `run.finished` (JSW-47): its result was the API's 429 after a `rejected` rate-limit event. `key`, `window` (`five_hour` / `seven_day`, the event's `rateLimitType`), `resets_at` (ISO 8601, from its `resetsAt`; null when it gave none). An interruption, not a crash: "Resume after the reset" carries it on |
| `run.released` | Run | JSW-64: a queued run that waited for the usage window (its `not_before`: a limit resume's reset, or a job run queued under the hold) goes now, because a run that started after the limit stop made a request (its usage has turns, JSW-69) and ended without one (the window reopened). `key`, `job` (or null), `was` (the `not_before` it had, ISO 8601), `not_before` (now: the sensor requests it on its next tick; or later, JSW-177: a limit still holds and resets before the time it waited for, so it moved up to that reset, and `why` says so), `resume` (it is a limit resume); JSW-65: `by` (`liveness`, or who pressed "Resume now") and `why` (the later run's evidence, or the user's word), `now: true` when the user's word released it |
| `run.cancelled` | Run | `by`, `was` (its status before); `lost: true`, `killed` when it was dead already. A running one's `run.finished` comes once its process has ended: until then it holds what it works in (JSW-177) |
| `run.relinked` | Run | JSW-128: `jsw run relink RUN` read a finished run's record from the world again. `by`, `kind`, `was` and `now` (an assigner's issue keys, from Jira: the issues its account created in its window; an executor's or a reviewer's PR URLs, from GitHub by the issue's branch), `request` (`{id, status}` of the backlog request an assigner's run plans, after it moved on; else null) |
| `run.queued` (a handover run) | Run | JSW-56: `kind` `handover`, `by` (who asked), `lead` (the lead whose brief it makes), `conversation` (the conversation it forks); `revises`, `key`, `profile` null or empty. Its `run.finished` `outcome` is `written` (a final message, stored as that lead's brief: an `agent.handover_written` with `how` `late`), `brief_too_long` (JSW-59: too long for a start line to carry, not stored) or `not_written` |
| `run.qa_skipped` | Run | an executor run whose report named a QA plan, and no QA run was queued (JSW-51): `key`, `plan`, `reason` (`no_browser`: this station doesn't run QA, `station` its name; `refused`: the queue refused it), `detail` (the sentence). A QA run's own events are `run.*` (`kind` `qa`); its `run.finished` `outcome` is `qa_passed` / `qa_failed` / `qa_incomplete` / `qa_not_needed`, or empty when its last line was no marker |
| `setup_run.queued` | Run | as `run.queued` |
| `setup_run.started` | Run | as `run.started` |
| `setup_run.activity` | Run | as `run.activity` (left out unless `include=activity`) |
| `setup_run.finished` | Run | as `run.finished` |
| `setup_run.limit_stopped` | Run | as `run.limit_stopped` |
| `setup_run.released` | Run | as `run.released` |
| `setup_run.context_high` | Run | as `run.context_high` |
| `setup_run.context_limit` | Run | as `run.context_limit` |
| `setup_run.over_time` | Run | as `run.over_time` |
| `setup_run.cancelled` | Run | as `run.cancelled` |
| `ask.created` | RunAsk | `run` (its run's id), `kind` (`question` / `permission`), `tool_name` |
| `ask.answered` | RunAsk | `run`, `kind`, `status` (`answered` / `allowed` / `denied` / `expired`), `by` (who, or why it expired); `scope` and `rule` when the answer allowed a tool rule; `rule` when a rule allowed it without a card; `relayed` (true) when an agent recorded the user's own answer to a question card (JSW-55: `by` is then `admin (relayed by lead-3)`) |

### Jobs (JSW-62) and job kinds (JSW-63)

A project's job (`core.jobs`): a skill or a prompt, a manager and its agents. Its runs are `run.*` (`kind` `manager` or `agent`):
their `run.queued` adds `job` (the job's id) and `node` (a manager's step, `plan` / `start` / `report`, or an agent's
node id), and `lost_resume: true` when it resumes a run the app lost (once), `retry: true` when a Retry queued it. Every
state change of the job is `job.<what>`, its subject the `Job`, its payload's `state` the state it moved to.

| type | subject | payload |
| -- | -- | -- |
| `job.created` | Job | `by`, `kind` (the kind's name, JSW-63, or null: a prompt job), `skill` (what it runs: a name as invoked, a skill folder's path to follow, or "" for a prompt job), `prompt` (true for a prompt job), `drive` (`fresh` / `continue` / `terminal`), `title`, `team` (its name, or null: the station's default), `driver` (a terminal job's session label, or null) |
| `job.plan_proposed` | Job | the manager proposed the plan: `state` `plan_ready`, `by`, `nodes` (how many) |
| `job.plan_run` | Job | the plan card's Run: `state` `running`, `by`, `nodes` (the plan as run), `edits` (`[{op, …}]`: the user's merges, drops, adds and edits) |
| `job.plan_revise` | Job | Revise with a note: `state` `planning`, `by`, `note` |
| `job.reporting` | Job | every agent ended: `state` `reporting`, `agents` (its agent runs) |
| `job.report` | Job | the report handed: `by`, `path` (from its checkout's root), `chars` |
| `job.done` | Job | `state` `done`, `by` |
| `job.stopped` | Job | the work's own failure: `state` `stopped`, `reason`, `run` (the run that stopped it, or null), `from` (the state it stopped in). It waits for whoever drives: Retry, or cancel |
| `job.retried` | Job | `state` (the one it stopped in), `by`, `run` (the run queued again's predecessor, or null) |
| `job.taken_over` | Job | the app drives a terminal job on: `by`, `state`, `session_id` (the conversation it resumes) |
| `job.resumed` | Job | JSW-65, "Resume now" on a paused job: `by`, `now` (true), `state`, `resumed` (the ids of its nodes' limit-stopped runs whose sessions it resumed; its held runs are released, `run.released`) |
| `job.cancelled` | Job | `state` `cancelled`, `by` |
| `job_kind.created` | JobKind | JSW-63, Jobs → Kinds: a kind added: `by`, `name`, `skill` (its reference), `title` |
| `job_kind.updated` | JobKind | `by`, `changed` (the fields), `name`, `skill`, `title` |
| `job_kind.removed` | JobKind | `by`, `jobs` (how many of its jobs stay, their kind nulled), `name`, `skill`, `title` |

### Jobs version 2: a machine's jobs

A job driven by an XState machine (`core.machine_jobs`). Its machine moves it: a `machine_job.moved` for each step, its
blocks' own events beside it. `job`, in the others' payloads, is the `MachineJob`'s id, `block` the `JobBlock`'s, `at` the
machine's state.

| type | subject | payload |
| -- | -- | -- |
| `machine_job.created` | MachineJob | `by`, `machine` (its folder's name), `sha256` (of its files, as the job keeps them) |
| `machine_job.moved` | MachineJob | a step taken: `number`, `event` (`xstate.init`, a block's end, or one from outside), `from`, `to`, `by` (who sent the event, or ""), `started` (the blocks it started: `agent`, `agents`, `askUser`) |
| `machine_job.stuck` | MachineJob | its next event can't be taken: `at`, `event`, `error`. It waits for a retry or a cancel |
| `machine_job.retried` | MachineJob | `by`, `was` (the error it was stuck on) |
| `machine_job.ended` | MachineJob | `at` (the final state: `done`, `cancelled`), `from`, `by` |
| `machine_card.asked` | JobBlock | a card waits for a person: `job`, `block`, `at`, `title`, `answers` |
| `machine_card.answered` | JobBlock | `job`, `block`, `at`, `answer`, `by`; `relayed: true` when the lead handed on the user's answer |
| `machine_card.closed` | JobBlock | the job went on without its answer: `job`, `block`, `at` |
| `machine_task.started` | JobTask | an agent was given a task: `job`, `block`, `at`, `role`, `task` (its item's id, or "") |
| `machine_task.asked_again` | JobTask | its answer had the wrong shape, and it is asked once more: `job`, `block`, `at`, `role`, `why` |
| `machine_task.ended` | JobTask | `job`, `block`, `at`, `role`, `task`, `status` (`done`, `failed`, or `left`: the job went on without it), `error` |

### The usage window

| type | subject | payload |
| -- | -- | -- |
| `limit.window_open` | WindowWord | JSW-65: the user's word that the usage window is open ("Resume now" on a run or a job): `by` (who pressed it), `run` (the run, or null), `job` (the job, or null), `at` (ISO 8601). Newer evidence than every limit stop that ended before it: the station's runs waiting for the window are released (`run.released`); a limit stop after it brings the hold back |

### Instances, their ops, landings and merge conflicts

| type | subject | payload |
| -- | -- | -- |
| `instances.refresh_requested` | Project | `by` |
| `instances.refreshed` | Project | `instances` (how many were read), `changed` (how many rows changed state): the refresh asked for is done, its resources check too |
| `instances.refresh_lost` | Project | `asked` (when it was asked for), `error` (why): the refresh asked for never ran, so the liveness sweep dropped it (the queued rows' rule, JSW-68); a new one may be asked for |
| `instance.state` | Instance | `key`, `n`, `from`, `to` (its state before and after: `running`, `stopped`, …; `from` null for a new row) |
| `instance.gone` | Instance | `key`, `n`, `path`; `wiped_by` when a wipe retired it |
| `instance.adopted` | Instance | a `playground/<name>` worktree made outside the app (a terminal's `repos.sh playground` or `./stack clone`) got its playground row from the instances sync (item 410, item 376): `branch`, `path` |
| `instance.converted` | Instance | a playground's row became its issue's (JSW-123, Convert to issue, `core.convert.adopt`): `key` (the issue), `n`, `from` (`playground/<name>`), `to` (the branch its worktree reads now), `run` (the convert run), `prs` (its PR URLs, members first) |
| `instance.agent_linked` | Instance | a lead conversation's subagent was linked to a playground (`core.playground_agents`): `playground` (its name), `link` (the row's id), `agent` (the subagent's id), `session` (the lead's conversation), `lead` (its label), `description`, `by` |
| `instance.merged_outside` | Instance | `key`, `reason` (the machine's): the story machine (`repos.sh next`; `repos.sh gate` before JSW-93) started reading `merged` and no landing of the app merged it, by hand on GitHub or a session's own `gh` (JSW-44) |
| `instance_op.queued` | InstanceOp | `action` (`start` / `stop` / `teardown` / `wipe`), `key`, `n`, `by`; `reason: "landed"` for the app's own stop of a landed issue's instance (`by` is then `app: landed`, `core.landed_stops`) |
| `instance_op.started` | InstanceOp | `action` |
| `instance_op.finished` | InstanceOp | `action`, `status`, `error`; `left` (what a wipe left behind); `lost: true` when liveness finished it, `copied: true` from a copied database |
| `landing.queued` | Landing | `key`, `by`, `by_agent_session` (the agent session that asked, JSW-116: its own `jsw wait --mine` doesn't wake on it; null for a staff session's Merge); `after` (the landings ahead of it) or `resumes` (the paused landing it carries on); `policy` for an agent's merge by policy (JSW-44): `by`, `policy` (`approved-green` / `approved`), `grant`, `from` (`project` / `issue`), `review_run`, `phase`, `prs` (`slug`, `number`, `base`, `head`), `heads` (the short shas the summary names), `checks_green`, `qa`, `summary` (what its PR comments say) |
| `landing.started` | Landing | `key` |
| `landing.step` | Landing | `key`, `step` (`merge`, `review`, `gate` (an old landing's: none since JSW-92), `tip`, `conflicts`, `paused`; `comment`, a merge by policy's record on the PR; `ci`, its landing PR's checks under "approved and green", JSW-60), `ok` |
| `landing.finished` | Landing | `key`, `status`, `error`, `merged` (the PRs it merged); `lost: true` when liveness finished it |
| `landing.cancelled` | Landing | `key`, `by`; `resolution` when a merge by policy paused on a conflict isn't carried on (`by` is `resolution`) |
| `story.read` | Story | JSW-92: a read of `repos.sh story` (the story machine) moved what it shows: `key` (the story), `state` (layer 2: `planned` / `collecting` / `refresh` / `qa` / `failed` / `stopped` / `unknown`, then its branch's layer-1 state), `action`, `who`, `branch`, `features` (`{key: state}`), `exit`, `error` (why the read gave no answer, `""` when it did), `by` (what read it: `sync`, a step's asker, `run N`, `landing N`) |
| `machine.answer` | MachineAnswer | JSW-92: a read of `repos.sh next <KEY>` (the story machine, for every kind of issue) moved what it shows: `key`, `kind` (`single` / `feature` / `story`), `story` (a feature's), `branch`, `state`, `action`, `who`, `code`, `notice` (`ready-for-done`), `exit`, `error` (why the read gave no answer), `by` |
| `story_action.queued` | StoryAction | `key` (the story), `kind` (`read` / `start` / `cut` / `advance` (the machine's script step, `repos.sh advance`), or the user's command, JSW-92: `dismiss` / `confirm-fixes` / `override` / `release-hold` / `relink`, run by the plugin through the app's confirmed entry: the user's click on an edge is a `relink`; the lead's edit is `story.edge_added` / `story.edge_removed`), `target` (a start's or a relink's feature, else the story), `by` |
| `story.edge_added` | Story | `key` (the story), `feature`, `depends_on` (feature depends on depends_on: Jira's "Blocks" link, written by the app for the lead's edit, the `plan` scope: JSW-92 round 5), `by` |
| `story.edge_removed` | Story | `key`, `feature`, `depends_on`, `by` |
| `story_action.started` | StoryAction | `key`, `kind`, `target` |
| `story_action.finished` | StoryAction | `key`, `kind`, `target`, `status`, `error`, `run` (a start's executor run, a cut's QA run, or null); `lost: true` when liveness finished it, `copied: true` from a copied database |
| `resolution.started` | Resolution | `key`, `by`; `run`, `grant`, `sensitive` (the agent's), `screen: true` (the merge screen's), `again` (a review asked again) |
| `resolution.pushed` | Resolution | `key`, `by`, `commits` (each repo's commit) |
| `resolution.reviewing` | Resolution | `key`, `run` (the resolution review) |
| `resolution.finished` | Resolution | `key`, `status` (`approved` / `failed` / `abandoned`), `error` or `by` |
| `grant.set` | Grant | `scope`, `level`, `key`, `allow`, `value` (`merge`'s policy, else `""`), `by` |
| `grant.cleared` | Grant | `scope`, `level`, `key`, `allow`, `value`, `by`; `replaced_by` when a new grant took its place |
| `tool_rule.set` | ToolRule | `rule`, `level`, `key`, `allow`, `by`, `ask` (the ask it was allowed from, or null) |
| `tool_rule.cleared` | ToolRule | `rule`, `level`, `key`, `allow`, `by`; `replaced_by` |
| `run_limit.set` | RunLimit | a project's limit for a kind of run: `kind`, `what` (`time`: `minutes`, null for no notice; `context`: `tokens`), `default` (the kind's), `by` |
| `run_limit.cleared` | RunLimit | as `run_limit.set`; `replaced_by` when a new limit took its place (cleared alone: its runs take the default) |

### Issues

| type | subject | payload |
| -- | -- | -- |
| `issue.edited` | Project | `key`, `fields` (what the review screen wrote to Jira), `by` |
| `issue.approved` | Project | `key`, `by`, `at` |

### Onboarding and the Setup tab

| type | subject | payload |
| -- | -- | -- |
| `project.registered` | Project | `by`, `repo_path`, `jira_key` |
| `project.imported` | Project | the viewer import's counts |
| `project.team_config_written` | Project | `by`, `created` |
| `project.secrets_written` | Project | `by`, `keys` (their names, never a value) |
| `project.credentials_source_set` | Project | `by`, `profile`, `removed_keys` |
| `project.credential_profile_created` | Project | `profile`, `keys`, `by` (for each project that names the profile) |
| `project.credential_profile_changed` | Project | `profile`, `keys`, `by` |
| `project.resources_checked` | Project | `fails`, `before` (the check's FAIL rows now and before: only when they changed) |
| `statuscheck.queued` | StatusCheck | `by` |
| `statuscheck.started` | StatusCheck | — |
| `statuscheck.finished` | StatusCheck | `status`, `fail_rows`; `error`, `lost: true` when liveness finished it |
| `setup_action.queued` | SetupAction | `kind` (`base_branch` / `workflow_trial`), `by`, `params` |
| `setup_action.started` | SetupAction | `kind` |
| `setup_action.finished` | SetupAction | `kind`, `status`; `error`, `lost: true` when liveness finished it |

### The syncs' heartbeats (left out unless `include=sync`)

| type | subject | payload |
| -- | -- | -- |
| `project.git_synced` | Project | `commits`, `branches`, `worktrees` |
| `project.jira_synced` | Project | `mode` (`full` / `incremental`), `since`, `issues`, `removed` |
| `project.conversations_synced` | Project | `files`, `changed`, `unchanged` |
| `project.muse_synced` | Project | the project's Muse files: `files`, `unchanged`, … |

### The backlog (JSW-35)

| type | subject | payload |
| -- | -- | -- |
| `backlog_item.added` | BacklogItem | `by`, `status`, `title`, `source`; `tags` (their names, backlog 1020) when it was added with some |
| `backlog_item.edited` | BacklogItem | `by`, `status`, `fields`; `refs` `{was, now}` (the refs before and after the edit, JSW-127) when the refs changed; `tags` `{was, now}` alike (backlog 1020) |
| `backlog_item.triaged` | BacklogItem | `by`, `status`; `request` when making that request triaged it on the way (backlog 1020) |
| `backlog_item.merged` | BacklogItem | `by`, `status`, `into` |
| `backlog_item.rejected` | BacklogItem | `by`, `status`, `reason` |
| `backlog_item.reopened` | BacklogItem | `by`, `status`, `was`; `from` (the item it was merged into) or `reason` |
| `backlog_item.in_request` | BacklogItem | `by`, `status`, `request` |
| `backlog_item.returned` | BacklogItem | `by`, `status`, `request`, `why` |
| `backlog_item.planned` | BacklogItem | two shapes. A request's plan: `by`, `status`, `request`, `keys` (the issues its run created). Done by an issue (JSW-127, `backlog.done_by_issue`): `by`, `status`, `keys` (the item's issue keys now, this one included), `issue` (the key it was done by), `via` (`jsw` for an agent, `app` for staff), no `request` |
| `backlog_tag.made` | BacklogTag | backlog 1020: a tag added to the project's list (`core/backlog_tags.py`): `by`, `name` |
| `backlog_tag.renamed` | BacklogTag | `by`, `name`, `was`: on every item that has it, which emit nothing of their own |
| `backlog_tag.merged` | BacklogTag | its subject is the tag that stays: `by`, `name`, `was` (the tag that is gone), `items` (the ids of the items that had it) |
| `backlog_tag.removed` | BacklogTag | `by`, `name`, `items` (the ids of the items it was taken off) |
| `backlog_request.made` | BacklogRequest | `by`, `items`, `title` |
| `backlog_request.edited` | BacklogRequest | `by`, `fields`; `items` when they changed |
| `backlog_request.discarded` | BacklogRequest | `by` |
| `backlog_request.planning` | BacklogRequest | `by`, `run` (its assigner run), `team` (JSW-61: its team's name, or null). `again: true` when the planning run of a failed one goes on: it is planning again, with its items (JSW-177) |
| `backlog_request.planned` | BacklogRequest | `by`, `run`, `keys` (the issues it created) |
| `backlog_request.failed` | BacklogRequest | `by`, `run` and `error`, with `keys` when its plan had made issues already (JSW-177), or `error` and `stopped: true` (staff stopped it, while its run waited for a reply or for the usage limit) |
| `backlog_request.team_changed` | BacklogRequest | JSW-61: its team switched (planning or planned): `by`, `from`, `to` (the teams' names; `from` null when it had none) |

### Ideas (JSW-52)

Every payload has `by` and `idea` (the idea's id); the subject is the idea, its questions' events included, so each
belongs to the idea's project.

| type | subject | payload |
| -- | -- | -- |
| `idea.added` | Idea | `by`, `idea`, `title`, `status`, `source` |
| `idea.edited` | Idea | `by`, `idea`, `fields` (`title`, `words`, `body`, `refs`, and the link kinds changed: `depends_on`, `alternative_to`, `part_of`) |
| `idea.status` | Idea | `by`, `idea`, `status`, `reason` (`""` when none was given) |
| `idea.promoted` | Idea | `by`, `idea`, `items` (the backlog items it made, each with its own `backlog_item.added` before it) |
| `idea.question_added` | Idea | `by`, `idea`, `question` (its number) |
| `idea.question_answered` | Idea | `by`, `idea`, `question`, `relayed` (a session recorded the user's answer) |
| `idea.question_withdrawn` | Idea | `by`, `idea`, `question`; `reason` when one was given |

### Epics (JSW-76)

The epic is a Jira Epic; its issues are its children in Jira (their changes are the Jira sync's). The app's own things
linked to it are `EpicLink` rows: each link change is an event, its subject the link, `key` the epic (so `issue=<KEY>`
follows an epic), `kind` (`idea`, `item`, `request`, `job`, `ref`) and `target` (the thing's id, or a ref's path or
URL, as text).

| type | subject | payload |
| -- | -- | -- |
| `epic.created` | Project | a new Epic made in the project's Jira from the app (as the assigner): `key`, `summary`, `by`, `read` (false when reading it back failed: the next Jira sync brings it) |
| `epic.linked` | EpicLink | `key`, `kind`, `target`, `by`; `moved_from` (the epic it was on) when a thing moved here; `via` when the link flowed down (`idea:<id>`: an item promoted from the epic's idea; `items`: a request made of the epic's items) |
| `epic.unlinked` | EpicLink | `key`, `kind`, `target`, `by` (the link's id is the subject's; the row is gone) |

### Agents' identity (JSW-41), the lead conversation and away mode (JSW-55)

None carries a start code or a token. `conversation` is a Claude Code conversation's id (not a secret).

| type | subject | payload |
| -- | -- | -- |
| `agent.session_created` | AgentSession | `label`, `role`, `lane`, `scopes`, `for` (its user), `by`. A lead conversation made in the Lead view is `role` `lead`, with `instructions` (the standing instructions' version its start line carries, or null) JSW-56; JSW-59: `brief_of` (the predecessor whose brief it carries, or null), `brief` (that brief's version, or null) and `without_brief` (true: the user chose to start it without one, the predecessor had none) |
| `agent.session_started` | AgentSession | `label`, `role`, `lane`, `scopes`, `for` (its start code was exchanged for its token), `conversation` (the conversation it is bound to from then on, `""` for none) |
| `agent.session_renewed` | AgentSession | a station session's token was traded for a new one by its hub: `label`, `role`, `lane`, `scopes`, `for`, `expires_at` (the new one's) |
| `agent.session_revoked` | AgentSession | `label`, `role`, `lane`, `scopes`, `for`, `by` (the user; or the session its conversation signed in again as, which took its place) |
| `agent.lead_handed_over` | AgentSession | the lead that ended, because a new lead conversation was bound: `label`, `role`, `lane`, `scopes`, `for`, `conversation` (its own), `to` (the new lead's label), `to_session` (its id), `to_conversation`, `by` (the new lead's name) |
| `agent.lead_seat_taken` | LeadSeat | who shares the seat with the user now: `holder` (the live lead's label, or `user`: none, after a revoke), `session` (its id, or null), `by`; `conversation` with a lead |
| `agent.away_on` | AgentSession | the live lead's away mode was switched on: `label`, `role`, `lane`, `scopes`, `for`, `boxes` (the boxes ticked: `merge`, `done`, `wipe`, `approve`, `answer`, `permission`), `until` (its end, or null), `by` |
| `agent.away_off` | AgentSession | switched off: the same keys, and `reason` (`switched off`); or the lead ended with it on: `label`, `role`, `lane`, `scopes`, `for`, `by`, `reason` (`handover`, `revoked`) |
| `agent.away_changed` | AgentSession | a box or the end changed: the keys of `agent.away_on`, and `added`, `removed` (boxes) |
| `agent.away_expired` | AgentSession | its `until` passed (recorded within a minute; the boxes were inert from that moment): `label`, `role`, `lane`, `scopes`, `for`, `boxes`, `until` |
| `agent.lead_instructions_changed` | LeadInstructions | JSW-56: the user saved the lead's standing instructions (Settings → Lead): `version` (the new one), `previous` (or null), `chars`, `by`. The text isn't in the event |
| `agent.handover_written` | AgentSession | JSW-56: a lead's handover brief was stored: `label`, `version`, `how` (`lead`: the live lead wrote it, `/jira-sdlc:handover`; `late`: a handover run made it from its conversation), `by` (the lead's name, or `run <id>, asked by <user>`), `chars`, `run` (a late one's run id, else null). The brief isn't in the event |
| `lead_thread.opened` | LeadThread | backlog 992: an open thread of the lead's was written down (`core/lead_threads.py`): `text`, `waits_on` (`user`, `lead`, or what else in words), `ref` (what it hangs on, or `""`), `by`, `by_user` (true: the user, false: the live lead) |
| `lead_thread.edited` | LeadThread | the same keys, as they are now, and `was` (the changed ones as they were) |
| `lead_thread.closed` | LeadThread | the same keys, and `ending` (how it ended; `""` when the user left it out) |
| `lead_thread.reopened` | LeadThread | the same keys, and `ending` (what it had been closed with) |
| `lead_thread.read` | LeadSeat | the live lead said it has read changes of the user's (`jsw lead thread read N…`): `count` (changes), `by` |
| `agent.away_used` | AgentSession | the lead was let through by a box: `label`, `role`, `lane`, `scopes`, `for`, `box`, `key` (the issue, `""` for none), `call` (the request: method and path), `by`. What it asked for may still be refused by its own conditions (a merge by the project's policy) |

### Signing in by a link (backlog item 49)

A session's request to sign in, which the user allows or denies on its page (`core/login_requests.py`). None carries the
request's secret, its check code or a token. Every payload has what was asked: `label` (`""`: none), `scopes`, `lane`,
`hours`, `conversation` (`""` for none) and `address` (where the call came from).

| type | subject | payload |
| -- | -- | -- |
| `agent.login_requested` | LoginRequest | the keys above |
| `agent.login_allowed` | LoginRequest | and `allowed_scopes`, `allowed_hours` (as asked, or less), `by` |
| `agent.login_denied` | LoginRequest | and `by` |
| `agent.login_ended` | LoginRequest | and `reason`: `time` (nobody answered), `not collected` (allowed, but the session never came for its token), `replaced` (the session asked again). One whose time passed is recorded within a minute; it could no longer be allowed from that moment |
| `agent.login_collected` | LoginRequest | its token was handed over, once: and `session` (the agent session's id), `as` (its label). `agent.session_created` and `agent.session_started` come with it |

### Stations (JSW-45, on the hub)

None carries a start code or a token: the token is in the station's file only (`core/stations.py`).

| type | subject | payload |
| -- | -- | -- |
| `station.added` | Station | `name`, `kind`, `url` (its entry point), `expires_at` (its token's), `by` |
| `station.repaired` | Station | `name`, `expires_at` (the new token's), `by` |
| `station.renewed` | Station | this hub traded its token for a new one: `name`, `expires_at` (the new one's) |
| `station.removed` | Station | `name`, `url`, `by` (the row is gone after it: its `subject_id` names no row) |
| `station.checked` | Station | `name`, `health` (`ok` / `down` / `refused`), `api`, `events` (its handshake, null when unread), `refusal` (why it wasn't read, `""` when it was), `live_runs` (null when unread), `by` (`schedule`; `pull`: it answered again after it was away or not all up, said only when something changed; or who asked) |
| `station.edited` | Station | `name`, `web_url` (its UI's address as the hub's browser reaches it, `""` for none, JSW-46), `by` |

**A station's copies** (JSW-46, stations N1, `core/station_sync.py`): the hub pulls each station's outbox by cursor and
keeps read-only copies of its events (`StationEvent`) and runs (`StationRun`). The station's own events are not
re-emitted here: these say that a copy was made, so the hub's screens read again.

| type | subject | payload |
| -- | -- | -- |
| `station.events_copied` | Station | `name`, `count` (the page's events copied), `after` (the cursor before), `cursor` (after), `runs` (the station's run ids re-read with it) |
| `station.run_copied` | StationRun | `station` (its name), `run` (its id on the station), `kind`, `status`, `outcome`, `key` (its issue), `waiting` (its pending cards). Its `issue_key` is the run's, its `project` this hub's project of it (null for none) |
| `station.pull_state` | Station | `name`, `state` (`stale`: no answer for `JSW_STATION_STALE_S`; `stopped`: its token, a refused read or a version mismatch, `reason` says which; `pulling`: it answered again after it was stale), `was`, `reason` |

### Worker profiles and costs

| type | subject | payload |
| -- | -- | -- |
| `profile.created` | WorkerProfile | `by`, the profile's fields |
| `profile.updated` | WorkerProfile | `by`, `changed`, the profile's fields |
| `profile.retired` | WorkerProfile | `by`, `changed`, the profile's fields |
| `team.created` | Team | JSW-61, Settings → Teams: `by`, `name`, `roles` (each role's profile name, or null: the built-in default) |
| `team.updated` | Team | `by`, `changed` (`name`, the roles), `name`, `roles` |
| `team.default_set` | Team | the station's default team changed: `by`, `team` (the new default's name, or null: none), `from` (the previous default's name, or null) |
| `prices.set` | CostSetting | `by`, `models`, `window_k_usd`, `resume_short_max_tokens`, `resume_long_max_tokens`, `context_warn_pct`, `context_high_pct` (JSW-58) |
| `qa.setting_set` | QaSetting | this station's QA (JSW-51, Settings → QA): `by`, `changed` (`enabled`), `station` |
