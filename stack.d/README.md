# stack.d: jira-sdlc-web's stack

`../stack` runs the app in the main checkout or as instance N (stack contract 3, the stack plugin's
`skills/_shared/contract.md`), and hands out its own instance numbers: `--instance auto --kind issue|job` takes the
lowest free N of the kind's range in a checkout that holds none, records it in N's home's `owner` file, and `teardown`
frees it (JSW-133). This folder holds what it reads:

| File | What it holds |
| -- | -- |
| `resources.conf` | the host resources: the name prefix, the main checkout's ports, the instance ranges (one per kind: issues, playgrounds, jobs, the trial), the subnet, the port block. Plain `KEY=value` lines, read by `./stack`, the stack plugin's `stack-resources.sh`, and the app's Resources page. In the jira-sdlc workspace the root `stack.d/resources.conf` is a copy: change both together |
| `STACK.md` | the survey's document for this repository on its own: its decisions and its `Members: none` line (read by `clone`, `discard`, `update` and the trial) |
| `lib.sh` | the helpers (named steps, `read_conf`, the ranges, `--instance auto`'s numbers, the members, services by PID file, ports, HTTP waits) |
| `main.sh` | the main checkout's `clone`, `discard` and `update`: the stack plugin's, copied unchanged; `../stack` supplies `update`'s hooks |
| `compose.instance.yml` | an instance's Postgres |

## Where an instance serves (JSW-30)

| | Main checkout | Instance N |
| -- | -- | -- |
| name in its URLs | `127.0.0.1` | `i<N>.localhost` |
| bind address | `127.0.0.1` | `127.0.0.1` |
| api | 8590 | `PORT_BASE + (N - 1) * PORTS_PER_INSTANCE` |
| dagster | 8690 | the same + 1 |
| frontend | 8790 | the same + 2 |
| Postgres | `127.0.0.1:53190` | `10.231.N.20:5432` on the instance's own network `jsw-net-i<N>`, no host port |

With `PORT_BASE=23000` and `PORTS_PER_INSTANCE=3`, instance 193 is
`http://i193.localhost:23578` (web app), `:23576` (API) and `:23577` (Dagster). Its highest
instance, 239 (the trial's range ends there), uses up to 23716 of the 1000-port block. The formula is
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
the main checkout's cookie.

**Why not a reverse proxy.** One port for every instance, routed by `Host`, would add a
long-running service and a dependency. The port block was already reserved and checked.

## The env file's addresses

An instance's env file (`$H/env`, mode 0600) is written at its first bootstrap. Its secrets
(Postgres password, `DJANGO_SECRET_KEY`) are kept until `teardown`. Its address keys
(`JSW_ALLOWED_HOSTS`, `JSW_CSRF_TRUSTED_ORIGINS`, `JSW_BIND_HOST`, `JSW_API_ORIGIN`,
`JSW_API_URL`, `DAGSTER_GRAPHQL_URL`) are derived from N and rewritten at every bootstrap. The
rest of the file is kept as it is. An instance made before JSW-30, at `10.231.N.1`, therefore
moves to `i<N>.localhost` at its next `./stack start --instance N`, without a teardown. Only
its browser sessions are lost, because their cookies were on the old host.
