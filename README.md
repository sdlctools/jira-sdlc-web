# jira-sdlc-web

The local web control plane for projects managed with the
[jira-sdlc plugin](https://github.com/sdlctools/plugins): their history (commits, Jira
issues, assistant conversations) and onboarding (register a project, its `.jst/` config, the
statuscheck checklist) today; starting and following skill runs and instances next. Design and build order: [docs/architecture.md](docs/architecture.md).

Django + DRF (system of record, Postgres) and Dagster (execution only), as in ControlFreak; a
React frontend from `react-mui-app-boilerplate-2026` with ControlFreak's design system
(`frontend/`, its own `CLAUDE.md` and `.claude/rules/` are binding there).

## Quickstart

```bash
(cd backend/xstate && yarn)   # one-time, as the venv and (cd frontend && yarn): XState, for the jobs of version 2
./stack start      # Postgres (Docker) → backend/.env.local if missing → migrate → API + Dagster
./stack status
./stack stop       # --infra also stops Postgres (data kept)

# one-time: the staff user every write needs (registering a project, the Setup tab's forms)
cd backend/server && $PWD/../../venv/bin/python manage.py createsuperuser && cd ../..

# one-time: the GitHub Web Viewer's history (reruns replace each project)
cd backend/server && $PWD/../../venv/bin/python manage.py import_viewer <viewer checkout>
```

| Service | URL |
|---|---|
| API | http://127.0.0.1:8590/api/v1/ (Swagger `/api/docs/`, admin `/admin/`) |
| Dagster | http://127.0.0.1:8690 |
| Frontend | http://127.0.0.1:8790 (Vite dev server; proxies `/api` and `/admin` to the API) |
| Postgres | 127.0.0.1:53190, database `jsw`, user `jsw` |

Ports and the instance subnet are in `stack.d/resources.conf`.

A playground's chat can also sit beside the playground's own running app, in Chrome's side panel: load the extension in
[frontend/extension/](frontend/extension/README.md).

**Signing in.** A browser keeps cookies per host, not per port, so each installation names its two cookies its own way,
`jsw_sessionid_<id>` and `jsw_csrftoken_<id>` (`backend/server/server/cookies.py`: the id comes from the computer and the
folder the app lives in, nothing to set). Two of these apps on `localhost` at two ports keep a login each. A script that
signs in reads the CSRF cookie's name from `GET /api/v1/auth/session/` (`csrf_cookie`), never a fixed one. Moving the
checkout's folder changes the names: sign in once more.

Everything listens on loopback. A machine a hub reads as a **station** (JSW-45) opts in to one more listener, the API
on its LAN address (`JSW_LAN_BIND` in its `backend/.env.local`); off loopback every request then needs a token or a
staff session. The firewall rule limiting that port to the hub is yours to add (e.g.
`sudo ufw allow from <hub> to any port 8590 proto tcp`): [docs/stations.md](docs/stations.md).

Four Dagster schedules keep the data current (git, Jira, Jira full nightly, conversations), on
from the start; see `docs/architecture.md` → *The syncs*. A sensor (`setup_queue`) runs the Setup
tab's statuschecks and a newly registered project's first sync (§8). Jira is read through the jira-sdlc
plugin's `jira.sh` (`JSW_PLUGIN_ROOT`, default the plugin checkout in
`~/src/skills-dev/claude-code-plugins`); the Setup tab's checklist runs its `statuscheck.sh`
from the same place, and needs one from JST-331 on.

## Tests and lint

```bash
cd backend/server && ../../venv/bin/pytest -q
venv/bin/pytest -q pipeline/tests          # from the root: the Dagster definitions, pipeline/dead_runs.py and pipeline/busy.py
ruff check . --exclude venv
D=$(mktemp -d) && DAGSTER_HOME=$D venv/bin/dagster definitions validate -m pipeline.definitions; rm -rf "$D"

# frontend (Yarn classic; Node from fnm)
cd frontend && yarn test:run && yarn lint && yarn build
yarn tsc -p ../backend/xstate              # from frontend/: the XState script and the machines (machines/)
```

The venv is `venv/` at the root (Python 3.14, made with `uv venv`); its pins are
`backend/requirements.txt` and `pipeline/requirements.txt`.

**The backend's tests write in the temporary folder and nowhere else.** Each has a scratch `JSW_DATA_ROOT` of its own
(`core/tests/conftest.py`), and a guard (`core/tests/write_guard.py`) refuses a write by the test process outside the
temporary folder (`TMPDIR`, else `/tmp`) and fails the test that made it, from a thread too and also when the code under
test catches the refusal. Through go only `/dev/null` and Python's `__pycache__`; what pytest writes for itself before the
collection and after the last test isn't watched. A `--basetemp` or a `PYTHONPYCACHEPREFIX` outside the temporary folder
is refused at the start: move them with `TMPDIR`. **It doesn't see**

- the programs a test starts (they only get the scratch folder through their environment);
- the files C code opens by itself (SQLite's), named pipes, device files and Unix sockets, a relative path given to
  `os.open` with `dir_fd`, a Python subinterpreter, and a file opened before the tests began; what a forked child is
  refused is told only to the child;
- a thread that a test leaves running, once the last test is over. The app's files it writes still go to a scratch folder,
  the run's own (`JSW_DATA_ROOT` in `settings_pytest.py`, removed when the process ends; a killed run leaves it in `/tmp`).

A test that does one of these keeps it in its `tmp_path` itself. The pipeline's tests run without the guard: they write
nothing outside (checked with `PYTHONPATH=backend/server venv/bin/pytest -p core.tests.write_guard pipeline/tests`).

What makes them fast is in the tests' settings alone: a fast password hasher (`core/tests/test_test_settings.py` fails
when the app's own settings name one) and a database that doesn't wait for the disk.

The page's tests always see UTC (`test.env` in `frontend/vite.config.ts`), whatever the PC's or the shell's time zone.
**What that costs**: a fault that shows only in another zone (a time shown as UTC to someone in Jerusalem) shows in no run,
not even on a PC in that zone, unless a test sets the zone itself. Two do: `timeScale.test.ts` and `LeadTab.test.tsx`.

Local runs use SQLite (`server/settings_pytest.py`). To run the backend suite on Postgres as CI does,
point `server.settings_pytest_pg` at a server whose user may create databases:

```bash
cd backend/server && DJANGO_SETTINGS_MODULE=server.settings_pytest_pg POSTGRES_PORT=<port> \
  POSTGRES_PASSWORD=<password> ../../venv/bin/pytest -rs   # POSTGRES_HOST/USER/DB default 127.0.0.1/jsw/jsw
```

### CI

`.github/workflows/ci.yml` runs on every PR into `development` or `main` and every push to them, on
GitHub-hosted runners, with no secrets. Its four jobs run in parallel, and they are the checks the
landing queue's merge check lists:

| Job | Runs |
|---|---|
| `backend` | XState installed (`backend/xstate`), then `pytest -rs` on Postgres 17 (a `postgres:17` service, `settings_pytest_pg`); the header's `database:` line names the server, and `JSW_NO_SKIPS=1` fails the run on a skipped test |
| `pipeline` | `pytest pipeline/tests`, then `dagster definitions validate -m pipeline.definitions` (a throwaway `DAGSTER_HOME`) |
| `frontend` | `yarn install --frozen-lockfile`, `yarn test:run`, `yarn lint`, `yarn build`, then `tsc -p backend/xstate` (the XState script and the machines) |
| `ruff` | `ruff check . --exclude venv` |

The versions are pinned at the top of the workflow: Python 3.14, uv, Node 24.22.2 and Yarn 1.22.22
(the dev machine's: the repo pins neither), ruff 0.15.22 (CI only, in neither requirements file).
The backend tests run some of the plugin's scripts for real (`repos.sh`, `gh.sh` in front of a fake
`gh`, the stack plugin's `stack-resources.sh`), so the job fetches `sdlctools/plugins` (public, anonymously) at
`JSW_PLUGIN_REF`, the commit the workspace records for its plugin member. Bump it with that pointer.

### Releases

`.github/workflows/cut-release.yml` and `release.yml`, with their logic in `.github/release/release.sh`, are the
jira-sdlc plugin's generic release pair (JSW-141), copied unchanged: never edit them here, copy the plugin's again.
Actions → Cut release (a bump, default minor) cuts `release/<X.Y.Z>` from `development` with a draft PR into `main`;
merging it tags `vX.Y.Z`, publishes the GitHub Release and merges `main` back into `development`. The version lives
only in the tag (`frontend/package.json`'s `0.0.0` is never published). The workspace pins this repo at its latest
release, so release it before the workspace. How it works and how to extend it:
[Create a release cycle](https://sdlctools.github.io/plugins/docs/step-by-step-installation/create-a-release-cycle).

## License

[Apache License 2.0](LICENSE) (SPDX `Apache-2.0`), covering the whole repo; see also [NOTICE](NOTICE).

Copyright 2026 The sdlctools authors
