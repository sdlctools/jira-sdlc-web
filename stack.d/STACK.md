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

A single repo, with no submodules of its own (`MEMBERS=none` in `stack.d/stack.conf`): in the jira-sdlc workspace it
is itself a member, and the workspace's `./stack` delegates its instance verbs here. It runs as the `spa-api` pattern,
plus a Dagster worker: a Django API, a Vite SPA, Dagster, and one Postgres per instance.

## Branches

Features merge into `development`, and `main` is released (`stack.d/stack.conf`'s `BASE_BRANCH` and
`PRODUCTION_BRANCH`, the one record of them): this repo's release workflows read them, and so does the workspace's
Release all, at the commit the workspace pins. Hotfixes: `hotfix/<name>` is cut from the production branch and its pull
request goes into it; the merge is a patch release (`release.yml` tags it), merged back into the base.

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
| Ports | 8590, 8690, 8790 | three loopback ports from the `PORT_BASE` block (four per instance, one spare), named `i<N>.localhost` | a host-only cookie per instance (JSW-30) |
| venv | `venv/` | own `venv/` (uv, hard links from its cache) | a requirements change stays in its branch |
| `frontend/node_modules` | installed | copied in | a lockfile change needs its own install |
| env file, PID files, logs, Dagster home | `backend/.env.local`, `logs/stack/`, `pipeline/.dagster_home` | own, in N's home (`STACK_INSTANCE_HOME`, else `~/.local/state/jsw/i<N>`) | secrets and state per instance |
| transcript copies (`data/conversations`) | the main checkout's | hard-linked | the copied rows point there |

## Diagram

```mermaid
flowchart LR
  subgraph main["Main checkout (127.0.0.1)"]
    m_web["frontend :8790"] --> m_api["api :8590"]
    m_dag["dagster :8690"]
    m_api --> m_db[("jsw-postgres :53190")]
    m_dag --> m_db
  end
  subgraph inst["Another checkout (instance N, iN.localhost)"]
    i_web["frontend :23000+4(N-1)+2"] --> i_api["api :23000+4(N-1)"]
    i_dag["dagster :23000+4(N-1)+1"]
    i_api --> i_db[("own Postgres, a copy of main jsw")]
    i_dag --> i_db
  end
  m_db -. "pg_dump at first start" .-> i_db
  plugin["jira-sdlc plugin scripts (JSW_PLUGIN_ROOT)"]
  projects["registered projects: checkouts, Jira, GitHub"]
  transcripts[("~/.claude/projects and the Muse store")]
  m_api --> plugin
  i_api --> plugin
  plugin --> projects
  m_dag --> transcripts
  i_dag --> transcripts
```

## Instances and ports

The project's decisions, which `stack.d/resources.conf` holds (JSW-136: the stack plugin's defaults since JSW-135).

| Decision | Value | Why |
| -- | -- | -- |
| Issues' worktrees | `16-31` | the default: sixteen at once |
| Playgrounds | `8-15` | the default |
| Jobs | `4-7` | the default: the app's job environments |
| Trials | `2-3` | the default |
| Long-running services | 3: api, dagster, frontend | what an instance reaches by address on the host; its Postgres is on the instance's own network (`<a.b>.N.20`), no host port |
| Ports per instance | 4 | 3 rounded up to a power of two: one spare for a service added later |

## What the stack needs from the host

`stack.d/resources.conf`: `NAME_PREFIX=jsw`, the main checkout's ports, `SUBNET=10.231.0.0/16`, the four aligned
ranges (issues 16-31, playgrounds 8-15, jobs 4-7, the trial 2-3), `PORT_BASE=23000`, `PORT_COUNT=128`,
`PORTS_PER_INSTANCE=4`, `SHARED_PORTS=53190`. The test servers (pytest, Vitest) listen on nothing. git, Docker with compose v2, curl, ss, setsid; an instance also uv and
Python 3.14, Node and Yarn (fnm) and the main checkout's `frontend/node_modules` (the step "Check the host"). The main
checkout's Postgres must run at an instance's first start (the copy's source): its port is `SHARED_PORTS`.

## What can be checked with nothing running

`cd backend/server && ../../venv/bin/pytest -q` (SQLite), `cd frontend && yarn test:run && yarn lint && yarn build`,
`ruff check . --exclude venv`. Anything through the browser needs the instance.

## Changes to the existing stack

| Today | Decided | Why |
| -- | -- | -- |
| ranges issues 64-127, playgrounds 128-191, jobs 192-223, the trial 224-239; `PORTS_PER_INSTANCE=3`, `PORT_COUNT=1000` | *Instances and ports*: the stack plugin's default ranges (2-31), 4 ports per instance, a block of 128 (23000-23127, `PORT_BASE` kept); a checkout already holding an N outside them keeps it until its teardown | sixteen issues at once is plenty on one machine, and a small block leaves the port range to other projects (JSW-134) |
| stack contract 2: the instance's N picked by the jira-sdlc executor's helper, the home from `JSW_INSTANCE_HOME`, the main checkout from `JSW_MAIN_CHECKOUT`; no main-checkout verbs of its own | stack contract 3 (JSW-133): `--instance auto` with `--kind issue` or `--kind job` takes the lowest free N of the kind's range and records it (its home's `owner` file), `status`'s first line names the instance, a start ends on `{"instance": N, "urls": …}`; `STACK_INSTANCE_HOME`, `STACK_MAIN_CHECKOUT`, `STACK_WORKTREES_DIR`; `clone`, `discard` and `update` from the stack plugin's `stack.d/main.sh` | the stack plugin's contract: `./stack` needs no host |

## Before the build

none

## Open questions

none

## Notes

- In the jira-sdlc workspace the root `./stack` runs every instance verb through this one, giving it
  `STACK_MAIN_CHECKOUT=<workspace main checkout>/jira-sdlc-web`; the workspace's `clone`, `discard` and `update` (the
  same `main.sh`, over its members, with the root's hooks) and its own `land` span the members, and this repository's
  are for it cloned alone.

## Changes

- 2026-12-13 JSW-133: written, for stack contract 3.
- 2026-12-13 JSW-133 (review of run 722): the diagram; `SHARED_PORTS`; the host's needs as the step "Check the host"
  checks them; the main checkout refuses an instance (stop and teardown of an orphan's N excepted).
- 2026-12-14 JSW-136: *Instances and ports*, the stack plugin's defaults: ranges 2-31, 4 ports per instance, a block
  of 128.
- 2026-12-16 JSW-147: *Branches*, the branch model the release workflows (`.github/release/release.sh branches`) read.
- 2026-12-16 JSW-151 (stack contract 4): the members and branches move to `stack.d/stack.conf`; this document is
  prose. The line below stays only until the workspace's main checkout runs a plugin and an app with JSW-151
  (`./stack update` after it lands): that older plugin, and the web app, read this repo's branches from it.

## Transitional (JSW-151)

Branches: . base=development production=main
