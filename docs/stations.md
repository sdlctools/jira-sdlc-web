# Stations (N0, JSW-45): a hub reading another machine over the LAN

A **station** is one entry point URL and a token, whatever is behind it. A PC running this app is a `pc` station; the
hub (the machine whose Settings → Stations you use) is a station too, and lists itself first. Each station owns its own
rows: the hub reads it, and keeps read-only copies of its runs, cards and events, pulled by cursor (N1, JSW-46: [below](#n1-jsw-46-the-hubs-copies-of-each-stations-work)).
Acting on a station's run is a command to that station (N3, later). There is no shared database.

## The front door: nothing anonymous off loopback

The app trusts loopback only. `core/front_door.py` (a middleware, after Django's authentication) decides every
request, for every URL (the API, the plain views such as `runs/<id>/` and the streams, `status/*`, `admin/`,
`api/schema/`, `api/docs/`):

| the request's `REMOTE_ADDR` | needs |
| -- | -- |
| loopback: `127.0.0.0/8`, `::1` (an IPv4-mapped `::ffff:127.x` too) | nothing more than before: the app behaves as it always has |
| anything else, or none | a live bearer token (`Authorization: Bearer <token>`, an agent session's) or a staff session; else **401** `{"error": reason}` |

Only `REMOTE_ADDR` counts: `X-Forwarded-For` and every other header are ignored. Two paths stay open off loopback
without either, both throttled (`login`, 10/min): `POST /api/v1/agent/exchange/` (the hub trades a start code there)
and `POST /api/v1/auth/login/` (a staff session is accepted, so its login is reachable; a 401 from the front door
carries the CSRF cookie, so the login can follow it). The throttle counts by `REMOTE_ADDR` too (`NUM_PROXIES: 0`): a
rotated `X-Forwarded-For` is the same client. A revoked or expired token is a 401, as everywhere.

## The station's side: the LAN bind

Off by default. On the station, in its own `backend/.env.local` (never committed; the example file has it commented
out):

```bash
JSW_LAN_BIND=10.0.0.3   # one of this machine's own addresses
```

Then `./stack restart api` (or `./stack start`). The main app's API also listens on `10.0.0.3:8590`: a second
`runserver` of the same code, the service `api-lan`, started, stopped and restarted with the api. Dagster, the
frontend, Postgres and every instance stay on loopback. `./stack start` refuses an address that isn't one of the
machine's own, a wildcard (`0.0.0.0`, `::`) or loopback. `./stack status` says `LAN bind: on` and the address, or
`off`; `./stack logs api-lan` is its log. Its wait at a start expects the front door's **401** from the machine's own
LAN address (that call isn't from loopback): a 200 there would mean the door is open, and the start fails.

To switch it off, remove the line and `./stack restart api`: the listener is stopped.

### The firewall rule is yours

The app doesn't touch the firewall. Limit the API port to the hub yourself, on the station, for example with `ufw`
(the hub at `10.0.0.2`):

```bash
sudo ufw allow from 10.0.0.2 to any port 8590 proto tcp
sudo ufw deny 8590/tcp    # everyone else (ufw denies by default when enabled; this says it)
sudo ufw status numbered
```

With `nftables` or `iptables`, the same idea: accept TCP to the API port from the hub's address only. The front door
still refuses anything without a token; the rule keeps the port from being probed at all.

## Pairing

1. **On the station**, Settings → Agents → New start code, role **Station**: scopes `read` and `sync` only (`command`
   comes with N3), no lane, never the lead; 12 h by default, 168 h (7 days) at most. Its start code is shown
   once, works once, for ten minutes.
2. **On the hub**, Settings → Stations → Add a station: a name (`pc2`: the agents' label rules), a kind (`pc`; cluster
   and service are listed, not offered yet), the entry point (`http://10.0.0.3:8590`) and the code.
3. The hub trades the code at the station's `POST agent/exchange/`, refuses any session that isn't a station's, and
   keeps the token **write-only**: `0600` in a `0700` `<config>/jira-sdlc/stations/` (`$XDG_CONFIG_HOME`, else
   `~/.config`), one `<name>.json` per station. An instance (JSW-29) keeps its own in its home's `stations/`, never the
   main app's; an instance without its home (`JSW_INSTANCE_HOME`) is refused, never sent to the main app's folder. The
   token is never in the database, an API answer, an event, a log line or the UI.

## What the hub shows and checks

Each row, checked on demand (Check) and every 15 minutes (with the `sync_instances` job): the handshake
(`GET status/version/`, `{api, events}`, as `jsw` checks it), refused on a mismatch with its reason on the row;
health (`status/health/`: `ok`, `down`, `refused` when its token is); last seen (the last call it answered); the
token's expiry (from the station's `agent/me/`), with **expires soon** (under a quarter of its life, at least an hour, at most half of it)
and **expired: re-pair**; its live runs (`active/`'s `live_runs`, the station's own count). Every call carries the
token, and goes to the entry point directly: no proxy, and no redirect followed (a `3xx` is an error on the row, its
`Location` the reason), so the token never reaches another host.

Actions: **Re-pair** (a new station session's code: the token file replaced, the row kept) and **Remove** (the row
and the token file; the session on the station stays until it is revoked there). Events: `station.added`,
`station.repaired`, `station.removed`, `station.checked` ([events.md](events.md)), none with a code or a token.

| endpoint (hub) | who |
| -- | -- |
| `GET stations/` | a read: the hub first, then each station |
| `POST stations/` `{name, kind, url, code}` | staff |
| `POST stations/<id>/repair/` `{code}` | staff |
| `POST stations/<id>/check/` | staff, or an agent with `sync` |
| `DELETE stations/<id>/` | staff |

## N1 (JSW-46): the hub's copies of each station's work

Each station owns its rows; the hub keeps **read-only copies** of its events and runs, pulled by cursor, and shows
them where its own runs are. Acting on a station's run is a command to that station (N3, later): nothing on the hub
writes a copy but the pull itself (`core/station_sync.py`; any other write raises `CopyRefused`, and the admin lists
the copies read only).

**The pull.** A sensor (`station_pulls`, `pipeline/stations.py`) launches one `station_sync` run per station whose
pull isn't stopped, one at a time per station (`jsw/station`), five stations side by side. Each run, for
`JSW_STATION_PULL_S` (300 s), with the station's token:

1. the handshake, `GET status/version/`: a mismatch with this hub's stops the pull;
2. `GET events/?after=<cursor>&limit=100&wait=<JSW_STATION_WAIT_S>` (30 s): the station's outbox after the cursor,
   its heartbeats and its runs' activity left out (the outbox's default). A page with `next` is read on with no wait.
   The station's own copy announcements (`station.events_copied`, `station.run_copied`, `station.pull_state`) are
   skipped, the cursor moved past them, so two apps that read each other (or one paired with itself) never echo;
3. the runs the page names (`run.*` / `setup_run.*` by their `Run` subject, `ask.*` by `payload.run`, as `jsw wait`
   reads them), each once: `GET runs/<id>/`. No answer for one, and the page isn't stored: it is read again;
4. **one transaction**: each event's copy (`StationEvent`, unique (station, origin id), never edited), each run's copy
   replaced from its fresh read (`StationRun`; its global id is (station, run id)), and the cursor moved to the page's
   last id. A restart resumes from the cursor, with nothing lost or doubled.

**Offline, stale, stopped.**

| what happens | the row says | then |
| -- | -- | -- |
| no answer, or a 5xx | `pull_error` (the reason), still pulling | tried again after 10 s |
| no answer for `JSW_STATION_STALE_S` (120 s) | **stale** (`stale_since`): the row and every copied run from it | the first answer clears it and catches up from the cursor |
| a 401 or 403, an expired token, no token file, a version mismatch | **stopped** (`pull_stopped`, the reason) | no retry: a re-pair, or a check that reads the station cleanly, starts it again |

**Where the copies show.** Active lists a station's issue as a row of its own, with its station's badge (`pc2`, or
`pc2 · stale`): while a copied run is queued or running, and for a day after the latest ended, unless this hub's
Jira read model has the issue Done. A copied run waiting on a card says **Answer on pc2**: answering from the hub is N3.
The issue view lists every station's copied runs under the hub's own in each role's tab: outcome, cost and its own
share, the profile, PRs, cards, report. The timelines (JSW-48) list them too, each entry naming its station
(`station_of`: `hub` for this hub's own rows), so `?station=pc2` picks one station's. Every screen updates from the hub's own event stream (`station.run_copied`,
`station.events_copied`, `station.pull_state`, [events.md](events.md)); the browser never polls a station.

**Teams are per station** (JSW-61, `core/teams.py`): which profiles a run gets depends on the subscription and models
active on that machine, so each station has its own teams and its own default team (Settings → Teams), never copied to
or from a hub. A request picks a station's team at Plan it (only this station can be ticked until N3, the others shown
with "needs N3"); a copied run carries the team it took its profile from by name (`team`, like `profile`).

**The web address.** A station's frontend stays on loopback (only its API is LAN-bound), so the hub can't guess where
its UI is. Set it on the row (Settings → Stations → Web address: an SSH tunnel's URL, or the station's own bind, as
`http://10.0.0.3:8790`); a copied run then links to its issue there. Without one, the row says where to act and
links nowhere.

**Removing a station** deletes its copies with it. Added again, it is pulled from the start of its outbox; the
unique (station, origin id) keeps that from doubling anything.

| setting (hub) | default | what |
| -- | -- | -- |
| `JSW_STATION_STALE_S` | `120` | no pull answer for this long: stale |
| `JSW_STATION_PULL_S` | `300` | how long each `station_sync` run pulls before it ends (the sensor launches the next) |
| `JSW_STATION_WAIT_S` | `30` | each outbox read's wait (0–60) |

| endpoint (hub) | who |
| -- | -- |
| `PATCH stations/<id>/` `{web_url}` | staff: its web address, `""` for none |
| `GET active/`, `GET issues/<KEY>/work/` | a read: the copies as rows (`station`) and `station_runs` |

## The contract between hub and station

App to app, so neither member's scripts: a hub calls another machine's app. These were the
workspace's contract rows until JSW-60. Renaming one of these fields, or the outbox's paging,
is a change to every hub.

| Interface | What it is | Where |
| -- | -- | -- |
| a hub reading a station (JSW-45), app to app: the hub's `core/stations.py` calls another machine's app at its entry point (`http://<LAN address>:<API port>`, the station's opt-in `JSW_LAN_BIND`) | `POST api/v1/agent/exchange/` `{code}` → `{token, session}` (open off loopback, throttled; the hub keeps the token only if `session.role` is `station`; it sends no `X-Jsw-Conversation`, so a station session is bound to no conversation, JSW-55), then with `Authorization: Bearer`: `GET status/version/` (`{api, events}`, refused on a mismatch with this hub's, the reason on the row), `status/health/`, `api/v1/agent/me/` (`session.expires_at`), `api/v1/active/` (`live_runs`). The **station** role (`core/agents.py` `STATION_SCOPES`): `read` and `sync` only, no lane, never the lead, the agents' expiry limits. Off loopback a request without a live token or a staff session is a 401 `{"error": reason}` on every URL (`core/front_door.py`, `REMOTE_ADDR` only). The token: `0600` in a `0700` `<config>/jira-sdlc/stations/<name>.json`, never in an answer, an event or a log | `jira-sdlc-web/backend/server/core/stations.py` (`_exchange`, `check`), `core/front_door.py`, `core/agents.py`, `jira-sdlc-web/docs/stations.md` |
| a hub's copies of a station's work (JSW-46, N1), app to app, with the station token above | in a loop (`station_sync`, one Dagster run per station at a time): `GET api/v1/events/?after=<cursor>&limit=100&wait=<s>` (the outbox's page: `results` in id order, `next` when there are more, which is read on with no wait; heartbeats and `run.activity` left out by default), then for each run a page names (`run.*` / `setup_run.*` by their `Run` subject, `ask.*` by `payload.run`, as `jsw wait` reads them) `GET api/v1/runs/<id>/` (`kind`, `status`, `outcome`, `issue_key(s)`, `profile.name`, `model`, `team` (JSW-61: the team's name, empty from a station before it), `session_cost_usd`, `own_cost_usd`, `report`, `prs`, `asks` with `questions`, the times, `activity`, `limit`, and from JSW-58 `summary`, an ended run's numbers, null from a station before it); a page is stored only when every run it names was read. The handshake (`status/version/`) at each run's start. A 401, 403 or version mismatch stops the pull with its reason; no answer is the station offline, stale after `JSW_STATION_STALE_S`. Renaming one of these fields, or the outbox's paging, is a change to every hub | `jira-sdlc-web/backend/server/core/station_sync.py` (`read_page`, `read_runs`, `run_of`, `copy_fields`), `core/station_copies.py`, `jira-sdlc-web/docs/stations.md` |
