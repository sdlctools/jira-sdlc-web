# AGENTS.md

Read [docs/architecture.md](docs/architecture.md) first; this file only lists what is easy to
get wrong.

- **Jira and git are the system of record for the work.** Their rows here (`Commit`,
  `JiraIssue`, `Branch`, `Worktree`, `Conversation`, …) are a read model, written only by the
  import and the sync jobs. Never model the issue lifecycle again in Django.
- **The plugin holds the process logic.** What a skill also decides (a feature's phase, the next
  action) comes from the plugin's scripts (`statuscheck.sh`, `repos.sh gate`), not from Python.
- **Secrets are write-only.** Never read, print or log `.jst/jira-sdlc-tools.local.env`; learn
  what you need from statuscheck's rows.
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
- **Lock only the rows you mean, on Postgres's terms**: the tests run on SQLite locally, which ignores
  `select_for_update()`. Postgres refuses to lock the nullable side of an outer join, so a lock
  with `select_related()` of a nullable foreign key takes `of=("self",)` (JSW-24). The core tests'
  `pg_locking` guard applies Postgres's rule to every locking query they run on SQLite; CI runs the
  suite on Postgres 17 itself (`settings_pytest_pg`, JSW-28), so a test must pass on both.
- **Unmeasured is not zero**: a metric that couldn't be read is null.
- **Copied code is owned here.** Files copied from ControlFreak say so in their first lines
  (`controlfreak@<sha>`); don't try to keep them in sync.
- **New dependencies need the human's approval.**
- Run `manage.py` with the venv's absolute path (`$PWD/../../venv/bin/python`): Python 3.14
  warns about a relative venv path.

## The plugin this app runs

This repository is a member of the **jira-sdlc workspace** (`sdlctools/jira-sdlc`), beside
the plugin member `jira-sdlc-plugin/`; the workspace's `AGENTS.md` lists the scripts this
app runs and parses (its contract with the plugin), which change together.

The app runs the plugin's own scripts (`jira.sh`, `statuscheck.sh`, the `.env` templates)
from the plugin **checkout** at `JSW_PLUGIN_ROOT`: by default the sibling member
`../jira-sdlc-plugin/plugins/jira-sdlc`, else (outside the workspace)
`~/src/skills-dev/claude-code-plugins/plugins/jira-sdlc`. Never the installed copy under
`~/.claude/plugins/cache/`: it lags, and before 0.9.5 its statuscheck logs the machine's
`gh` out and in (fixed by JST-331). Work started in the workspace is tracked in Jira
project JSW (the workspace's `.jst/`); the plugin repo on its own uses JST.
