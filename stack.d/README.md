# This app's stack

Pattern: `spa-api` plus a Dagster worker and a Postgres per instance (`compose-services`' part), for jira-sdlc-web
cloned alone or as the jira-sdlc workspace's member. Written for stack contract 3 by JSW-133 on 2026-12-13 from
`stack.d/STACK.md` at `cb96564`, by hand after `/stack:build`'s writing guide and the stack plugin's example (its
`lib.sh` numbering and `main.sh`); the decisions are the jira-sdlc workspace survey's (2026-11-24). The human's
answers there: an instance's database is a copy of main's, each instance gets its own venv, and the trial was run.
Moved to stack contract 4 by JSW-151 on 2026-12-16: the members and branches in `stack.d/stack.conf`, `main.sh` and the
release files copied again, `./stack`'s marker 4.

`../stack` runs the app in the main checkout or as instance N (stack contract 4, the stack plugin's
`skills/_shared/contract.md`), and hands out its own instance numbers: `--instance auto --kind issue|job` takes the
lowest free N of the kind's range in a checkout that holds none, records it in N's home's `owner` file, and `teardown`
frees it. The main checkout runs no instance: `--instance` there is refused, except `stop` and `teardown` of an
orphan's N (its checkout gone), never another existing checkout's. From a worktree `stop`, `restart` and `teardown`
refuse another existing checkout's N too, and a verb without `--instance` is refused: it is the main checkout's.

| File | What it holds |
| -- | -- |
| `../stack` | the verbs, each a list of named steps (`status`, `start`, `stop [--infra]`, `teardown`, `bootstrap`, `restart [--force]`, `logs`, `new-secret-key`), the first step of `bootstrap` and `start` "Check the host"; `update`'s hooks; `restart dagster` (and `restart all`) is refused (exit 3 busy, 4 unknown) while `pipeline/busy.py` reads work a restart would kill, `--force` restarting anyway |
| `resources.conf` | the host resources: the name prefix, the main checkout's ports, `SHARED_PORTS`, the instance ranges (one per kind: issues, playgrounds, jobs, the trial), the subnet, the port block. Plain `KEY=value` lines, read by `./stack`, the stack plugin's `stack-resources.sh`, and the app's Resources page. In the jira-sdlc workspace the root has none of its own (stack contract 4): its callers read this one |
| `stack.conf` | the survey's machine-read values: `MEMBERS=none` (read by `clone`, `discard`, `update` and the trial), the base and production branch (the release workflows, the workspace's Release all, jira-sdlc), the release's bump and members |
| `STACK.md` | the survey's document for this repository on its own, for people: its decisions and why |
| `lib.sh` | the helpers (named steps, `read_conf`, the ranges, `--instance auto`'s numbers, services by PID file, ports, HTTP waits). Its block *which processes are a service's* is the stack plugin's example's, byte for byte: the workspace's root `./stack` reads these PID files with its own copy of it. `<name>.pid` holds the number alone, `<name>.start` when it started, so a stop never signals a process that was given an old number |
| `main.sh` | the main checkout's `clone`, `discard` and `update`, with the members (`stack.conf`'s reader): the stack plugin's, copied unchanged; `../stack` supplies `update`'s hooks. `clone`, `discard` and `update` check the ranges first, as every instance verb does |
| `station.sh` | the main checkout's backup before a migrate, the record each `update` leaves, `autostart` (below, *Starting with the PC*); the workspace's root `./stack` reads it too |
| `compose.instance.yml` | an instance's Postgres |
| `../ops/docker-compose.yml` | the main checkout's Postgres |

## Services

| Service | Runs | Main checkout | Instance N | Ready when |
| -- | -- | -- | -- | -- |
| postgres | `postgres:17` in Docker | `jsw-postgres`, 127.0.0.1:53190 | `jsw-i<N>-postgres`, 10.231.N.20:5432 on `jsw-net-i<N>`, no host port | compose healthcheck `pg_isready -h 127.0.0.1 -U jsw -d jsw`: over TCP, which the image's temporary server of a new volume doesn't answer |
| api | `venv/bin/python manage.py runserver 127.0.0.1:<port>` | 127.0.0.1:8590 | `i<N>.localhost:<23000 + 4(N-1)>` | `GET /status/health/` → 200 |
| dagster | `venv/bin/dagster dev -m pipeline.definitions -h 127.0.0.1 -p <port>` | 127.0.0.1:8690 | `i<N>.localhost:<api + 1>` | `GET /server_info` answers |
| frontend | `yarn dev` (Vite, `JSW_BIND_HOST`, `JSW_FRONTEND_PORT`, `JSW_API_ORIGIN`) | 127.0.0.1:8790 | `i<N>.localhost:<api + 2>` | `GET /` → 200 |

**Postgres comes back with Docker** (a system upgrade restarts it): `./stack start` gives its container Docker's
`unless-stopped` policy, so one stopped on purpose (`./stack stop`, `stop --infra`) stays stopped. It is set on the
container (`docker update`), not in the compose files: that would make a running database's container anew. A PC that
already runs the app gets it with its next `./stack update` that restarts something (or `start`, or `restart`), the main
checkout's for each running instance's Postgres too; the containers and their data stay as they are. The services aren't
Docker's: they go on by themselves once the database answers.

## What an instance shares and what it gets

| Asset | Shared or isolated | Why | How |
| -- | -- | -- | -- |
| ports, name | isolated | two processes can't bind one address and port, and cookies are scoped by host, not port | three loopback ports per instance from the `PORT_BASE` block (`PORTS_PER_INSTANCE=4`: the three, rounded up to a power of two), named `i<N>.localhost` (below, *Where an instance serves*) |
| `jsw` database | isolated, a copy | real data at once; a branch's migration must not reach main | first start only: `pg_dump` of main's `jsw` restored in one transaction, its queued and running work marked failed, then `migrate`. Kept until `teardown` |
| `jsw_dagster` database | isolated, empty | main's run history and queued runs must not run again | created in the instance's Postgres |
| venv | isolated | a requirements change stays in its branch | `uv venv --python 3.14` + `uv pip install -r backend/requirements.txt -r pipeline/requirements.txt` into the checkout's `venv/`; a stamp holds the requirements' hash, so a changed file reinstalls |
| `frontend/node_modules` | isolated, copied | per checkout | `cp -a` from the main checkout when missing; a lockfile change needs `yarn install` in the checkout |
| XState (`backend/xstate/node_modules`) | isolated | a branch's version stays in its branch | `yarn install --frozen-lockfile` in `backend/xstate` (one package, from Yarn's cache when it is there); a stamp holds the lockfile's hash. The main checkout too: `./stack update` when the lockfile changed (the workspace's root hands it here), and every `start` and `restart` when the stamp differs, so the update that first brings XState needs nothing by hand; there a failed install is a warning, and the app starts |
| transcript copies (`data/conversations`) | hard links | the copied rows' `copy_path`s point there; the syncs replace a file by unlink + link, never writing through one | `cp -al` from main's into a temporary name, then `mv`. `data/backups` isn't copied, nor `data/files` (a chat's pictures: the copied chat says they aren't on this machine) |
| env file, PID files, logs, Dagster home | isolated | per-instance secrets and state | N's home: `STACK_INSTANCE_HOME`, else `~/.local/state/jsw/i<N>` |
| registered projects (checkouts, Jira, GitHub), `~/.claude/projects`, the Muse store | shared | there is one of each | read by the syncs; written only by a Setup action a tester confirms |

## Seed data

A copy of the main database (real data, confirmed by the human in the workspace's survey), with queued and running
work marked failed. `jsw_dagster` starts empty.

## Ignored files the app needs

| Path (in the main checkout) | Secret? | How the instance gets it | Per-instance keys rewritten |
| -- | -- | -- | -- |
| `backend/.env.local` | yes | not copied: the instance writes its own `$H/env` (`0600`) with generated secrets; only `JSW_UI_CHECK_USER`/`JSW_UI_CHECK_PASSWORD` are read from it, through the environment | all of them (Postgres host and password, `DJANGO_SECRET_KEY`, hosts, origins, URLs, Dagster home: below, *The env file's addresses*) |
| `frontend/node_modules` | no | copied | none |
| `data/conversations` | no (transcripts) | hard-linked | none |

## Shared services that must already run

The main checkout's Postgres (`jsw-postgres`, 127.0.0.1:53190), at an instance's first start only (the copy's source):
checked in the step "Copy the main database", started with `./stack start` in the main checkout. After that an
instance needs nothing from main. Its port is `SHARED_PORTS` in `resources.conf`, which the trial checks before it
starts anything.

## Host prerequisites

Each row is a check in the step "Check the host" (`bootstrap` and `start`; in the jira-sdlc workspace the root
`./stack` hands those verbs here, so this is its check too).

| What | Check |
| -- | -- |
| git | `git --version` |
| Docker Engine, usable without sudo | `docker info --format '{{.ServerVersion}}'` |
| Docker Compose v2 | `docker compose version` |
| curl | `curl --version` |
| ss (iproute2) | `ss -V` |
| setsid (util-linux) | `command -v setsid` |
| uv (instance) | `$JSW_UV`, else `~/.local/bin/uv --version` |
| Python 3.14 through uv (instance) | `uv python find 3.14` |
| Node + Yarn through fnm (instance) | `$JSW_NODE_BIN`, else `~/.local/share/fnm/aliases/default/bin/{node,yarn}` exist |
| The main checkout's `frontend/node_modules` (instance) | the directory exists |

## Starting with the PC

`./stack autostart on|off|status`, in the main checkout (the workspace's root hands it here). `on` writes and enables
`~/.config/systemd/user/jira-sdlc.service` for the PC's next start and starts nothing now; `off` removes it and stops
nothing; both can be run twice. It exits 2 where there are no systemd user units, or when the unit is another
checkout's, and `on` exits 1 with `NOT DONE` while root hasn't allowed the user's units to run without a login
(`sudo loginctl enable-linger <user>`). `./stack status` says it too.

- **The unit has none of a login shell's variables**, so `on` writes a `PATH` into it: the usual folders, Node's, and
  the folder of each tool the app calls by name that only your shell's `PATH` has. Installed one of them elsewhere, or
  moved Node or uv? Run `on` again. The services stay when the unit is stopped (`KillMode=process`).
- **What it does at the start** (`autostart run`; its log is `./stack logs autostart`): waits for Docker (5 min at
  most), starts Postgres, waits for the network (2 min at most), runs `./stack update`, then `./stack start`. With no network yet the
  app starts on the code it has; the update, and the LAN listener once its address (`JSW_LAN_BIND`) is this PC's, are
  made when the network comes.
- **An update that fails doesn't keep the app from starting.** One that couldn't pull leaves the code as it was. When
  its install or its migrate failed and the database is unchanged, the repos go back to the commits they had
  (`git reset --keep`: they were clean, and those commits are origin's) and the app starts on those. It isn't started
  only when the database doesn't fit the code: a migrate that failed part-way, or a database newer than the code. Then
  the reason and the backup are said, in `status` and the log.
- **Every `./stack update` leaves its result** in `logs/stack/last-update` (by hand too): when, whether it was complete,
  why not. `status` shows it, and a hub reads it. One refused because work runs leaves the record before it.

**Backups.** Before a migrate that has something to apply, in `update` and in `start`, the main checkout's `jsw` database is dumped to
`data/backups/jsw-<when>-before-<migration>.dump` (`0600`, in a `0700` folder, under `JSW_DATA_ROOT` when that is set) and read back
with `pg_restore --list`. No backup, no migrate. The last 5 migrations' are kept (`JSW_BACKUPS_KEEP`), the first and the
newest of each. To put one back, with the app stopped (`./stack stop`) and Postgres up:

```bash
docker exec -i jsw-postgres pg_restore -U jsw -d postgres --clean --create --if-exists --exit-on-error < data/backups/<file>
```

This replaces the whole database: what was written since the backup is lost. Then put the code on the commit of that
time (the backup's name says before which migration), and `./stack start`.

`JSW_AUTOSTART_UNIT` names the unit otherwise, for a trial that must not touch the real one.

## The app's secret key

`DJANGO_SECRET_KEY`, in the main checkout's `backend/.env.local` or an instance's env file: what the app signs its
sign-ins with. An env file `./stack` makes has a random one (backlog 1105). An app whose key is public (the example's, or
no `DJANGO_SECRET_KEY` line: the settings then fall back to one that is in the repository too) is told so in one line, at
every `start`, `restart` and `update` and in `status`, until it is changed. So is one whose key is empty: Django refuses that, the app answers
nothing, and `start` ends at its wait, which is why the line comes first:

```bash
./stack new-secret-key                    # the main checkout; an instance: --instance auto
```

It writes a random key on that one line (the file stays `0600`) and restarts the api, if it runs. Stopped between the
two, the api goes on with the old key, and `status` says so, with the command that ends it. Everybody signs in once
more; agents' tokens go on (the app keeps a sha256 of each, no signature). No key is ever printed or logged.

## Trial notes

The trial copies main's `jsw` database (about 20 MB), so main's Postgres must be running (`SHARED_PORTS`). While an
instance runs, its Dagster schedules are on: a trial or instance that lives past a quarter hour syncs the registered
projects too (Jira GETs, git and transcript reads).

## Where an instance serves (JSW-30)

|  | Main checkout | Instance N |
| -- | -- | -- |
| name in its URLs | `127.0.0.1` | `i<N>.localhost` |
| bind address | `127.0.0.1` | `127.0.0.1` |
| api | 8590 | `PORT_BASE + (N - 1) * PORTS_PER_INSTANCE` |
| dagster | 8690 | the same + 1 |
| frontend | 8790 | the same + 2 |
| Postgres | `127.0.0.1:53190` | `10.231.N.20:5432` on the instance's own network `jsw-net-i<N>`, no host port |

With `PORT_BASE=23000` and `PORTS_PER_INSTANCE=4`, instance 16 (the first issue's) is
`http://i16.localhost:23062` (web app), `:23060` (API) and `:23061` (Dagster); each instance's fourth port is spare.
Its highest instance, 31 (the issues' range ends there), uses up to 23123 of the 128-port block (23000-23127). The formula is
the stack contract's (the stack plugin's `_stack.sh` `stack_ports`), so every caller computes the same
ports from N, and the Resources page shows each instance's ports.

The services bind loopback only. Browsers resolve every `*.localhost` name to loopback by
themselves, and so does curl, so nothing on the host has to be configured to open an instance. The
app's own calls to its API (`JSW_API_URL`, which a skill run's permission asks use) go through
the system resolver. systemd-resolved answers `*.localhost`. Elsewhere, add a hosts line. The
start's step *Check the instance's name* warns when the name doesn't resolve to loopback.

**Why a name per instance, not only a port.** Cookies are scoped by host, not by port. Django
answers an instance only on its name (`JSW_ALLOWED_HOSTS=i<N>.localhost`), and the session and
CSRF cookies are host-only (no `SESSION_COOKIE_DOMAIN`), so signing in on one instance doesn't
sign you in on another one, or on the main checkout (`127.0.0.1`, a different host). The
frontend (Vite) proxies `/api`, `/admin` and `/static` to the API by address with
`changeOrigin: false`, so Django sees the browser's `Host`. An instance's ports opened by
address (`127.0.0.1:<port>`) get a 400 from Django, so no one can sign in there and overwrite
the main checkout's cookie. The cookies' names are each installation's own too (`backend/server/server/cookies.py`, from
the computer and the instance's home, or the checkout), so even on one host two apps keep a login each; the host stays
the first wall.

**Why not a reverse proxy.** One port for every instance, routed by `Host`, would add a
long-running service and a dependency. The port block was already reserved and checked.

## The env file's addresses

An instance's env file (`$H/env`, mode 0600) is written at its first bootstrap. Its secrets
(Postgres password, `DJANGO_SECRET_KEY`) are kept until `teardown` (`new-secret-key` changes the second). Its address keys
(`JSW_ALLOWED_HOSTS`, `JSW_CSRF_TRUSTED_ORIGINS`, `JSW_BIND_HOST`, `JSW_API_ORIGIN`,
`JSW_API_URL`, `DAGSTER_GRAPHQL_URL`) are derived from N and rewritten at every bootstrap. The
rest of the file is kept as it is. An instance made before JSW-30, at `10.231.N.1`, therefore
moves to `i<N>.localhost` at its next `./stack start --instance N`, without a teardown. Only
its browser sessions are lost, because their cookies were on the old host.
