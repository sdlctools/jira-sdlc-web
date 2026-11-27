# jira-sdlc-web

The local web control plane for projects managed with the
[jira-sdlc plugin](https://github.com/kantorv/jira-sdlc-tools): their history (commits, Jira
issues, assistant conversations) and onboarding (register a project, its `.jst/` config, the
statuscheck checklist) today; starting and following skill runs and instances next. Design and build order: [docs/architecture.md](docs/architecture.md).

Django + DRF (system of record, Postgres) and Dagster (execution only), as in ControlFreak; a
React frontend from `react-mui-app-boilerplate-2026` with ControlFreak's design system
(`frontend/`, its own `CLAUDE.md` and `.claude/rules/` are binding there).

## Quickstart

```bash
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

Four Dagster schedules keep the data current (git, Jira, Jira full nightly, conversations), on
from the start; see `docs/architecture.md` → *The syncs*. A sensor (`setup_queue`) runs the Setup
tab's statuschecks and a newly registered project's first sync (§8). Jira is read through the jira-sdlc
plugin's `jira.sh` (`JSW_PLUGIN_ROOT`, default the plugin checkout in
`~/src/skills-dev/claude-code-plugins`); the Setup tab's checklist runs its `statuscheck.sh`
from the same place, and needs one from JST-331 on.

## Tests and lint

```bash
cd backend/server && ../../venv/bin/pytest -q
venv/bin/pytest -q pipeline/tests          # from the root: the Dagster definitions and pipeline/dead_runs.py
ruff check . --exclude venv
D=$(mktemp -d) && DAGSTER_HOME=$D venv/bin/dagster definitions validate -m pipeline.definitions; rm -rf "$D"

# frontend (Yarn classic; Node from fnm)
cd frontend && yarn test:run && yarn lint && yarn build
```

The venv is `venv/` at the root (Python 3.14, made with `uv venv`); its pins are
`backend/requirements.txt` and `pipeline/requirements.txt`.
