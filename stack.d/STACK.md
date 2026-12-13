# Stack: sdlctools/jira-sdlc-web

Written for stack contract 3 by JSW-133 (2026-12-13), from the stack that existed (`./stack`, first copied from
controlfreak@ada8bed, contract 2 since item 410) and the jira-sdlc workspace's own survey document
(`stack.d/STACK.md` at the workspace root), which holds the decisions in full. This repository is also used on its own
(cloned alone, or in CI); this document is what its own `./stack` reads.

## What it is

The jira-sdlc web control plane: Django + DRF on Postgres (the read model, events), Dagster (the syncs and the sensors
that run skill runs, setup actions and instance ops) and a React/Vite frontend that proxies `/api`, `/admin` and
`/static` to Django. It runs the jira-sdlc plugin's scripts from a sibling checkout (`JSW_PLUGIN_ROOT`).

## Project type

| | Value | Evidence |
| -- | -- | -- |
| Repo layout | `single` | no submodules; in the jira-sdlc workspace it is a member, and the workspace's `./stack` delegates its instance verbs here |
| Run pattern | `spa-api` (plus a Dagster worker) | Django API, Vite SPA, Dagster, one Postgres per instance |

Members: none

## Components

| Component | What it does | Runs as | Listens on (main) | Ready when |
| -- | -- | -- | -- | -- |
| postgres | `jsw` (the app) and `jsw_dagster` (Dagster's storage) | Docker: `ops/docker-compose.yml` (main), `stack.d/compose.instance.yml` (instance) | 127.0.0.1:53190 | compose healthcheck |
| api | Django + DRF | `venv/bin/python manage.py runserver` | 127.0.0.1:8590 | `GET /status/health/` → 200 |
| dagster | schedules, sensors, ops | `venv/bin/dagster dev -m pipeline.definitions` | 127.0.0.1:8690 | `GET /server_info` answers |
| frontend | the React UI | `yarn dev` in `frontend/` | 127.0.0.1:8790 | `GET /` → 200 |

## Resources in two places

| Resource | Main checkout | Another checkout (instance N) | Why |
| -- | -- | -- | -- |
| Postgres `jsw` | `jsw-postgres`, volume `jsw_pgdata` | own container on its own network; at its first start a copy of the main `jsw`, its live work marked failed | real data at once; a branch's migration never reaches the main data |
| Postgres `jsw_dagster` | in `jsw-postgres` | own, empty | the main checkout's runs never run again |
| Ports | 8590, 8690, 8790 | three loopback ports from the `PORT_BASE` block, named `i<N>.localhost` | a host-only cookie per instance (JSW-30) |
| venv | `venv/` | own `venv/` (uv, hard links from its cache) | a requirements change stays in its branch |
| `frontend/node_modules` | installed | copied in | a lockfile change needs its own install |
| env file, PID files, logs, Dagster home | `backend/.env.local`, `logs/stack/`, `pipeline/.dagster_home` | own, in N's home (`STACK_INSTANCE_HOME`, else `~/.local/state/jsw/i<N>`) | secrets and state per instance |
| transcript copies (`data/conversations`) | the main checkout's | hard-linked | the copied rows point there |

## What the stack needs from the host

`stack.d/resources.conf`: `NAME_PREFIX=jsw`, the main checkout's ports, `SUBNET=10.231.0.0/16`, the four aligned
ranges (issues 64-127, playgrounds 128-191, jobs 192-223, the trial 224-239), `PORT_BASE=23000`, `PORT_COUNT=1000`,
`PORTS_PER_INSTANCE=3`. Docker with compose v2, uv and Python 3.14, Node and Yarn (fnm), curl. The main checkout's
Postgres must run at an instance's first start (the copy's source).

## What can be checked with nothing running

`cd backend/server && ../../venv/bin/pytest -q` (SQLite), `cd frontend && yarn test:run && yarn lint && yarn build`,
`ruff check . --exclude venv`. Anything through the browser needs the instance.

## Changes to the existing stack

| Today | Decided | Why |
| -- | -- | -- |
| stack contract 2: the instance's N picked by the jira-sdlc executor's helper, the home from `JSW_INSTANCE_HOME`, the main checkout from `JSW_MAIN_CHECKOUT`; no main-checkout verbs of its own | stack contract 3 (JSW-133): `--instance auto --kind issue|job` takes the lowest free N of the kind's range and records it (its home's `owner` file), `status`'s first line names the instance, a start ends on `{"instance": N, "urls": …}`; `STACK_INSTANCE_HOME`, `STACK_MAIN_CHECKOUT`, `STACK_WORKTREES_DIR`; `clone`, `discard` and `update` from the stack plugin's `stack.d/main.sh` | the stack plugin's contract: `./stack` needs no host |

## Before the build

none

## Open questions

none

## Notes

- In the jira-sdlc workspace the root `./stack` runs every instance verb through this one, giving it
  `STACK_MAIN_CHECKOUT=<workspace main checkout>/jira-sdlc-web`; the workspace's own `clone`, `discard`, `update` and
  `land` span its members, and this repository's are for it cloned alone.

## Changes

- 2026-12-13 JSW-133: written, for stack contract 3.
