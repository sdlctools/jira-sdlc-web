# AGENTS.md

Read [docs/architecture.md](docs/architecture.md) first; this file only lists what is easy to
get wrong.

- **Jira and git are the system of record for the work.** Their rows here (`Commit`,
  `JiraIssue`, `Branch`, `Worktree`, `Conversation`, …) are a read model, written only by the
  import and the sync jobs. Never model the issue lifecycle again in Django.
- **The plugin holds the process logic.** What a skill also decides (a feature's phase, the next
  action) comes from the plugin's scripts (`statuscheck.sh`, the story machine's `repos.sh next`), not from Python.
- **Secrets are write-only.** Never read, print or log `.jst/jira-sdlc-tools.local.env` or a
  credential profile (`~/.config/jira-sdlc/profiles/`, JSW-37); learn what you need from
  statuscheck's rows (`credentials` names the source). Tests run on a scratch `XDG_CONFIG_HOME`
  (`core/tests/conftest.py`), never the machine's profiles.
- **Every status change emits an Event**, through `core.events.emit`, called last in its
  transaction; never git or a subprocess between `emit` and the commit.
- **Dagster runs are steps, not lifecycles**: long-lived things are rows with their own state,
  and each action on them is one run. The one human wait inside a run is a skill run's ask
  (it holds its run until answered, up to `JSW_ASK_TIMEOUT_S`, an hour), which is why skill
  runs have their own slots in `pipeline/dagster.yaml`. Ops call `core` functions; they don't
  write rows themselves.
- **A row a Dagster run claims heartbeats, and `core/liveness.py` owns when it is lost** (JSW-19):
  never a timeout of a lifecycle's own. Beat through its subprocesses (`worker_proc.beating`, and
  `worker_proc.communicate` for a new subprocess helper), finish the row whatever goes wrong after
  the claim, and leave a row that liveness finished meanwhile as it is.
- **Every `core` module imports first in a fresh process** (JSW-125): a Dagster op imports its one module right after
  `django_env.setup()`, so a cycle the API and the tests never meet (they load its other end first) fails only
  there. Break a cycle at its base (`core/story_reads.py`) or with a function-level import;
  `core/tests/test_imports.py` and `pipeline/tests/test_fresh_ops.py` fail when one comes back.
- **Lock only the rows you mean, on Postgres's terms**: the tests run on SQLite locally, which ignores
  `select_for_update()`. Postgres refuses to lock the nullable side of an outer join, so a lock
  with `select_related()` of a nullable foreign key takes `of=("self",)` (JSW-24). So does one read by `.first()` or as a
  list: most models are ordered by their project, so without `of` it locks the project's row in full, which every event of
  the project needs at its commit: a deadlock (JSW-177; `.get()` drops the order). The core tests'
  `pg_locking` guard applies Postgres's rule to every locking query they run on SQLite; CI runs the
  suite on Postgres 17 itself (`settings_pytest_pg`, JSW-28), so a test must pass on both.
- **A machine is its author's files** (`machines/<name>/`, architecture.md §6 *Jobs, version 2*): the machine editor and
  agentic-state open the same folder, so nothing of this app goes in it but `answers.ts` and `prompts.ts`. What comes next is the
  machine's to say, never Python's; `backend/xstate/` only calculates; a job's state is saved with what it starts, in one
  transaction (`core/machine_jobs.py`), never one before the other.
- **Unmeasured is not zero**: a metric that couldn't be read is null.
- **Copied code is owned here.** Files copied from ControlFreak say so in their first lines
  (`controlfreak@<sha>`); don't try to keep them in sync.
- **New dependencies need the human's approval.**
- Run `manage.py` with the venv's absolute path (`$PWD/../../venv/bin/python`): Python 3.14
  warns about a relative venv path.

## The plugin this app runs

This repository is a member of the **jira-sdlc workspace** (`sdlctools/jira-sdlc`), beside
the plugin member `jira-sdlc-plugin/`. What this app parses of the plugin's scripts and skills
is the plugin's **contract files**, `skills/_shared/contracts/*.txt` (one per interface, error and
exit-code forms included; the source carries a `contract: <name>` line, and each parser's docstring
names its file). `core/tests/test_contracts.py` reads every case through its parser, at the plugin
commit CI pins (`JSW_PLUGIN_REF` in `.github/workflows/ci.yml`, bumped in the PR that needs a newer
plugin) and at the commit the workspace's landing PR records. A change to one changes both members,
in one issue.

The app runs the plugin's own scripts (`jira.sh`, `statuscheck.sh`, the `.env` templates)
from the plugin **checkout** at `JSW_PLUGIN_ROOT`: by default the sibling member
`../jira-sdlc-plugin/plugins/jira-sdlc`, else (outside the workspace)
`~/src/skills-dev/claude-code-plugins/plugins/jira-sdlc`. Never the installed copy under
`~/.claude/plugins/cache/`: it lags, and before 0.9.5 its statuscheck logs the machine's
`gh` out and in (fixed by JST-331). Work started in the workspace is tracked in Jira
project JSW (the workspace's `.jst/`); the plugin repo on its own uses JST.

## The backlog from a session (JSW-35)

Findings and requests go into the app's backlog (`core/backlog.py`, the project's **Backlog** tab), not into
markdown. A coding-assistant session uses `jsw backlog` (the plugin's `jsw.sh`, JSW-43: the API, as its agent
session) or `manage.py backlog`; run the latter from `backend/server/` in the main checkout (`$PWD/../../venv/bin/python manage.py backlog …`), which writes the main app's database. **The lead conversation uses `jsw` for
all of it** (JSW-55): its triage, requests, plans and ideas' writes need no seat taken (it shares the seat with the
user) and are recorded as its own (`lead-3 for admin`), so it has no reason left for `manage.py`, which checks no
rights and records a free-text `--by`. Adding items is the `backlog` scope (JSW-100): the lead holds it, a manager
when its start code ticked it, a job's manager run by its own token; never a station, and never an executor's or a
reviewer's run (what a run found is filed afterwards, by the lead or a job that re-reads it). Another session relays
answers with `jsw`, and is refused the planning writes: those it leaves to the lead or the user. Each item records who
added it from the token (`added_by`), never from what the caller types. Every write on an item is a `jsw` verb
(JSW-127): `jsw backlog edit|triage|merge|reject|reopen|done`, recorded under the session's name (`lead-3 for admin`),
never a typed `--by`.

- **Refs on an edit** (JSW-127): `--ref` adds to the item's refs, `--no-refs` clears them first, so `--no-refs --ref X`
  leaves exactly `[X]`, in `jsw backlog edit` and `manage.py backlog edit` alike (the API's PATCH: `refs` replaces,
  `add_refs` adds after it). The `backlog_item.edited` event records `refs: {was, now}` when they changed.
- **Tags** (backlog 1020, `core/backlog_tags.py`): an item takes several from the project's one list, `jsw backlog add
  --tag T…`, `edit ID --tag T… --no-tag T…` (in any state), `list --tag T…` (the items with all of them), `jsw backlog
  tags` (the list, how many open items each has). Read the list before you add an item. A name it hasn't is refused with
  the closest one: the list is staff's and the lead's (`jsw backlog tags add|rename|merge|remove`), and a new tag is made
  only when none of them fits.
- **Tagging the items from before** (once per project; the user's, in the main checkout): `manage.py backlog tags suggest
  --out F` writes a line per open item with no tag, `number | tags | title`, its tags suggested from words found (the
  tag's name or its `--words`, in the title or three times in the text). It tags nothing: the user looks the file through
  and changes it, then `tags apply --file F` puts its tags on, all of them or none.
- **Done by an issue** (JSW-127, `backlog.done_by_issue`): `jsw backlog done ID --issue KEY` (`POST …/items/<id>/done/`
  `{issue}`, the plan scope) takes a new or triaged item to `planned` with `issue_keys` `[KEY]` (a planned item gets
  KEY added), and emits `backlog_item.planned` `{by, keys, issue, via}`. No status of its own: the issue's Done-ness is
  read from `JiraIssue` on read, as every planned item's. Any well-formed key is taken, synced or not (`known: false`
  until the sync). Refused in a request (its run plans it), merged or rejected (reopen first). A request's plan learning
  its issues (item 104) and Convert to issue linking a playground's items (item 431) are to call the same function.

```bash
manage.py backlog add --project <slug> --title T --by "<session label>" [--what W | --what-file F] [--why W | --why-file F] \
    [--urgency now|soon|later] [--impact high|medium|low] [--source human|session|run|review|lead|manager] [--ref R]… [--tag T]… [--run <id>]
manage.py backlog list --project <slug> [--status S] [--urgency U] [--impact I] [--source S] [--tag T]… [--q TEXT]   # several values: a,b
manage.py backlog show <id>
manage.py backlog edit <id> --by B [--title …] [--what … | --what-file …] [--why …] [--urgency …] [--impact …] [--no-refs] [--ref R]… [--tag T]… [--no-tag T]…   # --ref adds
manage.py backlog triage <id> --by B
manage.py backlog merge <id> --into <id> --by B
manage.py backlog reject <id> --reason R --by B
manage.py backlog reopen <id> --by B
manage.py backlog request make <id>… --title T --by B     # triaged items, in this order: a draft, its text prefilled
manage.py backlog request show <id>
manage.py backlog tags list --project <slug>
manage.py backlog tags add --project <slug> <name>… --by B
manage.py backlog tags suggest --project <slug> --out F [--words TAG=WORD,WORD]…     # a file to look through; tags nothing
manage.py backlog tags apply --project <slug> --file F --by B
```

`add`'s source defaults to `session`; `--what-file -` reads stdin. Planning a request isn't a command: it stays the
human's **Plan it** on the tab. **The output is a contract** (sessions parse it; `core/tests/test_backlog.py`
`test_the_commands_json_is_stable` fixes it): one JSON document on stdout; a refusal is its reason on stderr and exit
1 (a bad argument: argparse's usage, exit 2).

- an item (`add`, `show`, `edit`, `triage`, `merge`, `reject`, `reopen`): `id, project, title, what, why, urgency, impact, source, by, added_by_user, run, refs, status, merged_into, request, issue_keys, issues, reject_reason, idea, created, updated, epic, added_by, tags, merged_into_item, merged_items, requests, history`; `added_by` (JSW-100) is
  `{kind, session, run}`: `kind` `staff`, `agent`, `run`, `command` (this command: its `--by` is what it was
  told) or "" (from before), `session` `{id, label, role, name, conversation}` or null, `run` `{id, kind, job, node, issue, conversation}` or null; `issues` is `[{key, summary, status, known, story}]`,
  the planned issues as the Jira read model has them now (`story`: a story, a Jira Story with sub-tasks, under an Epic or not (JSW-75), its page `/stories/<KEY>`, JSW-73); `history` is `[{id, type, payload, created}]`, its events.
- `tags`, on an item: its tags' names, by name. `tags list` and `tags add`: `{tags: [{name, open, total}]}`, `open` its
  items not planned yet (new, triaged or in a request); `tags suggest`: `{file, suggested, without}`; `tags apply`:
  `{tagged, unchanged}`, items' ids.
- `list`: `{items: [the item's fields up to tags], counts: {new, triaged, in_request, planned, merged, rejected}}`.
- a request (`request make`, `request show`): `id, project, title, text, text_max, status, items, run, current_run, waiting_for_reply, can_stop, issue_keys, issues, error, by, created, updated, team, team_changes, epic, run_detail, history`;
  `items` is `[{id, title, status, position}]`, `team` `{id, name}` or null (JSW-61), `team_changes`
  `[{by, at, from, to}]`.
- `epic`, on an item, a request, an idea and a job (JSW-76): the epic it is on, `{key, summary}`, or null. Epics are
  `jsw epic …` (the plugin's `jsw.sh`; the API's `epics/<KEY>/`, `projects/<slug>/epics/`), not a `manage.py` command:
  a request on an epic sends its assigner `Epic: <KEY>`, and an item promoted from an epic's idea, or a request made of
  an epic's items, is on that epic.

**Ideas** (JSW-52, `core/ideas.py`, the project's **Ideas** tab): a stage before the backlog, a "what if" explored,
then promoted into items, or parked, or dropped. Its design is its `body`, in the database (every station and the lead
read the same one), not a `backlog/*.md` file; its open questions are rows the user answers in the app (or a session
records with `--relayed`, the user's words as they gave them in chat).

```bash
manage.py backlog idea add --project <slug> --title T --by B [--words W | --words-file F] [--body-file F] [--source S] [--ref R]… \
    [--conversation <id or session id>] [--moment <message uuid or timestamp>]
manage.py backlog idea list --project <slug> [--status seed,exploring,…] [--q TEXT]
manage.py backlog idea show <id>
manage.py backlog idea edit <id> --by B [--title …] [--words … | --words-file …] [--body-file …] [--ref R… | --no-refs] \
    [--depends-on ID…] [--alternative-to ID…] [--part-of ID…]      # a link option with no ids clears that kind
manage.py backlog idea status <id> seed|exploring|shaped|parked|dropped --by B [--reason R]   # dropped needs --reason
manage.py backlog idea promote <id> --by B --item-file F           # a JSON list of {title, what?, why?, urgency?, impact?}
manage.py backlog idea question add <id> --text T [--suggestion S | --suggestion-file F] --by B
manage.py backlog idea question answer <id> <n> --by B (--answer A | --answer-file F) [--relayed]
manage.py backlog idea question withdraw <id> <n> --by B [--reason R]
```

`idea add`'s source defaults to `session`; a file is `-` for stdin. The shapes are the API's
(`GET projects/<slug>/ideas/…`, `GET ideas/questions/`; `core/backlog_views.py`'s table), fixed by
`core/tests/test_ideas.py` `test_the_idea_commands_json_is_stable`:

- an idea's row (`idea list`): `id, project, title, status, source, by, open_questions, questions, items, created, updated, epic`; `open_questions`, `questions` and `items` are counts.
- an idea in full (`add`, `show`, `edit`, `status`, `promote`): the row's fields, but `questions` is the questions by
  number and `items` the backlog items promoted from it (`[{id, title, status}]`), and `words, body, drop_reason, added_by_user, refs, conversation, moment, links`; `conversation` is `{id, session_id, provider}` or null, `links`
  is `{depends_on, alternative_to, part_of, parts, depended_on_by}`, each `[{id, title, status}]` (`alternative_to`
  goes both ways).
- `idea list`: `{ideas: [rows], counts: {seed, exploring, shaped, promoted, parked, dropped}}`.
- a question (`question add`, `answer`, `withdraw`): `id, number, text, suggestion, status, answer, answered_by, answered_at, relayed, withdraw_reason, created`; in `GET ideas/questions/` also `idea: {id, title, status}` and
  `project: {slug, name}`.

A promoted item's `idea` is the idea's id (null otherwise), and its refs include `idea:<id>`.

Adding a field is fine; renaming or removing one is a change to every session's parser.
