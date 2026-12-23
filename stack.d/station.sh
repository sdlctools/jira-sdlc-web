# stack.d/station.sh: a station simply ready (sourced, never run): the main checkout's database backup before a migrate,
# the record each ./stack update leaves, and ./stack autostart (the app starts with the PC, on current code). Sourced by
# this ./stack and, for the update's record alone, by the workspace's root ./stack. What it decided: stack.d/README.md,
# "Starting with the PC".
#
# Needs from ./stack: ROOT, SERVER, PY, RUN, LOGS, LAN, env_get, compose, psql_cf, migrate, machine_addresses (after
# use_main), and lib.sh's log, refuse, warn, ok, bad, b.

# --- records: KEY=value lines, one line per value, replaced whole --------------------------------------------------
# last-update: at, ok (1, 0), kind ("", network, access, local, failed), reason, by (hand, autostart), backup
# last-autostart: at, ok, reason. In logs/stack/ of the main checkout; the app reads last-update (core/this_station.py).

# rec_value <value>: one line of 600 bytes at most, a remote's user and password taken out (a reason is shown on the
# hub's page). Read as bytes, so the same in every locale; the last sed takes off a UTF-8 character the cut went through.
rec_value() {
  LC_ALL=C tr '\n\r\t' '   ' <<<"$1" | LC_ALL=C sed 's/  *$//; s,://[^/@ ]*@,://,g' | LC_ALL=C cut -b1-600 \
    | LC_ALL=C sed 's/[\xC0-\xFF]$//; s/[\xE0-\xFF][\x80-\xBF]$//; s/[\xF0-\xFF][\x80-\xBF][\x80-\xBF]$//'
}
rec_write() { # rec_write <file> <key> <value> …
  local file=$1 tmp
  shift
  mkdir -p "$(dirname "$file")"
  tmp=$(mktemp "$(dirname "$file")/.rec.XXXXXX") || return 1
  while [ $# -ge 2 ]; do printf '%s=%s\n' "$1" "$(rec_value "$2")"; shift 2; done >"$tmp"
  chmod 644 "$tmp"
  mv -f "$tmp" "$file"
}
rec_get() { [ -f "$1" ] || return 0; sed -n "s/^$2=//p" "$1" | head -1; }
now_iso() { date -u +%Y-%m-%dT%H:%M:%SZ; }
local_time() { date -d "$1" '+%Y-%m-%d %H:%M' 2>/dev/null || echo "$1"; }

# from_this_boot <file>: the file was written since this PC started. A PID file from before names a process that is gone,
# and its number may be another process's by now.
from_this_boot() {
  local boot
  boot=$(awk '/^btime /{print $2}' /proc/stat 2>/dev/null || true)
  [ -z "$boot" ] || [ "$(stat -c %Y "$1" 2>/dev/null || echo 0)" -ge "$boot" ]
}

# --- the update's record -------------------------------------------------------------------------------------------

# update_reason <rc> <its stdout> <its stderr>: why an update isn't complete, one line; nothing when it is. Every failed
# step with the last line it said, then every repo it left alone, with main.sh's reason.
update_reason() {
  local steps skipped said
  steps=$(awk '
    /^::step-failed::/ { s = $0; sub(/^::step-failed::/, "", s); sub(/ \(exit [0-9]+\)$/, "", s)
                         out = out (out == "" ? "" : "; ") s " failed" (last == "" ? "" : ": " last); last = ""; next }
    /^::step::/ { last = ""; next }
    /[^[:space:]]/ { last = $0; gsub(/\033\[[0-9;]*m/, "", last); sub(/^[[:space:]]+/, "", last) }
    END { print out }' "$3")
  skipped=$(sed -n 's/.*"skipped": {\([^}]*\)}.*/\1/p' "$2" | sed 's/"\([^"]*\)": "\([^"]*\)"/\1: \2/g; s/^\.: /the workspace: /; s/, \.: /, the workspace: /')
  [ -z "$skipped" ] || skipped="not updated: $skipped"
  said="$steps${steps:+${skipped:+; }}$skipped"
  [ -n "$said" ] || [ "$1" = 0 ] || said=$(grep -v '^::' "$3" | grep -v '^[[:space:]]*$' | tail -1)
  printf '%s' "$said"
}

# recorded_update <record> <command…>: run an update, its output passed on as it is, and keep how it ended in <record>.
# Refused because work runs (exit 3), nothing was tried: the record before it stays.
recorded_update() {
  local rec=$1 dir rc reason kind="" backup by=${JSW_UPDATE_BY:-hand}
  shift
  unset JSW_UPDATE_BY   # a service this update restarts doesn't inherit it
  dir=$(mktemp -d) || return 1
  { "$@" 2>&1 >"$dir/out" | tee "$dir/err" >&2; } && rc=0 || rc=${PIPESTATUS[0]}
  if [ "$rc" != 3 ]; then
    reason=$(update_reason "$rc" "$dir/out" "$dir/err")
    if [ -n "$reason" ] || [ "$rc" != 0 ]; then
      case $reason in *"fetch failed"*) kind=network ;; *) kind=local ;; esac
      ! grep -q '^::step-failed::' "$dir/err" || kind=failed
      [ "$rc" != 4 ] || kind=failed
    fi
    backup=$(sed -n 's/^  backed up: //p' "$dir/err" | tail -1)
    # A migrate that fails again: the way back is still the backup from before it first ran, not one of what it left.
    if [[ $reason == *"Migrate failed"* && $(rec_get "$rec" reason) == *"Migrate failed"* && -f $(rec_get "$rec" backup) ]]; then
      backup=$(rec_get "$rec" backup)
    fi
    rec_write "$rec" at "$(now_iso)" ok "$([ -z "$kind" ] && echo 1 || echo 0)" kind "$kind" \
      reason "$reason" by "$by" backup "$backup" || true
  fi
  cat "$dir/out"
  rm -rf "$dir"
  return "$rc"
}

# --- the backup before a migrate ----------------------------------------------------------------------------------

BACKUPS_KEEP=${JSW_BACKUPS_KEEP:-5}
backups_dir() { local d; d=$(env_get JSW_DATA_ROOT); d=${d:-$ROOT/data}; echo "${d/#\~/$HOME}/backups"; }

# prune_backups <dir>: of the migrations backed up before, the newest BACKUPS_KEEP; of each one's backups, the first and
# the newest: a migrate that fails at every start would else push out the one copy from before it first ran.
prune_backups() {
  local f
  { ls -1 "$1" | grep -E '^jsw-[0-9TZ]+-before-.+\.dump$' || true; } | LC_ALL=C sort | awk -v keep="$BACKUPS_KEEP" '
    { l = $0; sub(/^jsw-[0-9TZ]+-before-/, "", l); f[NR] = $0; of[NR] = l; if (!(l in first)) first[l] = NR; last[l] = NR }
    END { for (i = NR; i > 0; i--) if (!(of[i] in rank)) rank[of[i]] = ++n
          for (i = 1; i <= NR; i++) if (rank[of[i]] > keep || (i != first[of[i]] && i != last[of[i]])) print f[i] }' \
  | while IFS= read -r f; do rm -f -- "$1/$f"; done
}

# backup_db <first pending migration>: pg_dump of the app's database into data/backups (0700), named by when and before
# what; written beside and moved in once pg_restore can list it, so a file there is a whole one.
backup_db() {
  local dir name tmp
  dir=$(backups_dir) name="jsw-$(date -u +%Y%m%dT%H%M%SZ)-before-$1.dump"
  ( umask 077; mkdir -p "$dir" ) && chmod 700 "$dir" || { log "  can't make $dir"; return 1; }
  rm -f -- "$dir"/.jsw-*.part   # a backup cut short
  tmp="$dir/.$name.part"
  if ! ( umask 077; compose exec -T postgres pg_dump -U jsw -d jsw -Fc --no-owner --no-privileges >"$tmp" </dev/null ) \
     || ! compose exec -T postgres pg_restore --list <"$tmp" >/dev/null; then
    rm -f -- "$tmp"
    log "  the database couldn't be backed up in $dir, so it wasn't migrated"
    return 1
  fi
  mv -f -- "$tmp" "$dir/$name" || return 1
  prune_backups "$dir"
  log "  backed up: $dir/$name"
}

# db_state: how the main database and this code fit, KEY=value lines (manage.py db_state); 1 when it can't be read.
db_state() { ( cd "$SERVER" && "$PY" manage.py db_state ); }

# migrate_main: the main checkout's migrate, backed up first when it will change anything. No backup, no migrate.
migrate_main() {
  local state first
  state=$(db_state) || { log "  what the database needs can't be read: not migrated"; return 1; }
  first=$(sed -n 's/^pending=//p' <<<"$state")
  if [ "$(sed -n 's/^fits=//p' <<<"$state")" = behind ]; then
    backup_db "$first" || return 1
  fi
  migrate
}

# --- autostart: the systemd user unit --------------------------------------------------------------------------------

AUTOSTART_UNIT="${JSW_AUTOSTART_UNIT:-jira-sdlc}.service"
AUTOSTART_MARK="# written by ./stack autostart on; ./stack autostart off removes it"
unit_file() { echo "$HOME/.config/systemd/user/$AUTOSTART_UNIT"; }

# user_manager: a shell with no login session's variables (ssh, cron) still reaches the user's systemd. Called in the
# shell that runs systemctl --user, before it: set inside a $(…), the variable would be lost.
user_runtime_dir() { echo "/run/user/$(id -u)"; }
user_manager() {
  local dir; dir=$(user_runtime_dir)
  if [ -z "${XDG_RUNTIME_DIR:-}" ] && [ -d "$dir" ]; then export XDG_RUNTIME_DIR="$dir"; fi
}

# units_missing: why this machine has no systemd user units; nothing when it has (after user_manager).
units_missing() {
  command -v systemctl >/dev/null 2>&1 || { echo "there is no systemctl"; return 0; }
  local said
  said=$(systemctl --user show --property=Version --value 2>&1) && [ -n "$said" ] && return 0
  echo "systemctl --user doesn't answer (${said:-no reason given})"
}

lingers() { [ "$(loginctl show-user "$(id -un)" --property=Linger --value 2>/dev/null)" = yes ] || [ -e "/var/lib/systemd/linger/$(id -un)" ]; }

# unit_top: the checkout the unit file starts; nothing when there is none.
unit_top() { [ -f "$(unit_file)" ] || return 0; sed -n 's/^# checkout: //p' "$(unit_file)" | head -1; }

# unit_path: the unit's PATH. A unit gets no login shell's, and the app finds claude, gh, jq and the rest by name: the
# usual folders, then the folder of each tool found only on the PATH of the shell that turned it on (never one of /run's
# or /tmp's, which are gone after a restart).
unit_path() {
  local path="$HOME/.local/bin:$NODE_BIN:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/snap/bin" t at dir
  for t in claude gh jq git docker curl ss setsid ssh node yarn; do
    PATH=$path command -v "$t" >/dev/null 2>&1 && continue
    at=$(command -v "$t" 2>/dev/null) || continue
    dir=$(dirname "$at")
    case $dir in /run/* | /tmp/* | [!/]*) continue ;; esac
    path+=":$dir"
  done
  echo "$path"
}

unit_quote() { local s=${1//\\/\\\\}; s=${s//\"/\\\"}; printf '"%s"' "${s//%/%%}"; }
unit_text() {
  local top=$1 v
  cat <<UNIT
$AUTOSTART_MARK
# checkout: $top
[Unit]
Description=jira-sdlc: update, then start

[Service]
Type=exec
# The app's services are this unit's leftovers: they stay when its script ends, and when the unit is stopped or removed.
RemainAfterExit=yes
KillMode=process
Environment=$(unit_quote "PATH=$(unit_path)")
Environment=$(unit_quote "LANG=${LANG:-C.UTF-8}")
UNIT
  for v in JSW_NODE_BIN JSW_UV JSW_CLAUDE_BIN; do
    [ -z "${!v:-}" ] || printf 'Environment=%s\n' "$(unit_quote "$v=${!v}")"
  done
  cat <<UNIT
ExecStart=/bin/bash $(unit_quote "${top//\$/\$\$}/stack") autostart run

[Install]
WantedBy=default.target
UNIT
}

# The checkout ./stack update and start run from: the workspace's when this member is in one, else this repository's.
autostart_top() { local t; t=$(this_checkout); [ -x "$t/stack" ] && echo "$t" || echo "$ROOT"; }

autostart_ours() { # refuse a unit of that name that isn't this checkout's
  local top
  [ -e "$(unit_file)" ] || return 0
  top=$(unit_top)
  [ -n "$top" ] || refuse "$(unit_file) isn't ./stack's: rename or remove it first"
  [ "$top" = "$(autostart_top)" ] || refuse "autostart is on for another checkout, $top: run ./stack autostart off there first"
}

autostart_on() {
  local why top file
  why=$(units_missing)
  [ -z "$why" ] || refuse "autostart needs systemd's user units, and this machine has none it can use: $why"
  autostart_ours
  top=$(autostart_top) file=$(unit_file)
  mkdir -p "$(dirname "$file")"
  unit_text "$top" >"$file.new" && mv -f "$file.new" "$file"
  systemctl --user daemon-reload
  systemctl --user enable --quiet "$AUTOSTART_UNIT" || { log "systemd refused the unit $file"; return 1; }
  log "  autostart: $(ok on), from this PC's next start: ./stack update, then ./stack start ($top)"
  if ! lingers; then
    log "NOT DONE: starting before anybody logs in: run  sudo loginctl enable-linger $(id -un)"
    log "  (systemd runs a user's units only from their first login, unless root says that user's may run without one)"
    return 1
  fi
}

autostart_off() {
  local why file
  why=$(units_missing)
  [ -z "$why" ] || refuse "autostart needs systemd's user units, and this machine has none it can use: $why"
  autostart_ours
  file=$(unit_file)
  if [ ! -e "$file" ]; then log "  autostart: off already"; return 0; fi
  systemctl --user disable --quiet "$AUTOSTART_UNIT" || true
  rm -f -- "$file"
  systemctl --user daemon-reload
  systemctl --user reset-failed "$AUTOSTART_UNIT" 2>/dev/null || true
  log "  autostart: off (what runs now goes on running)"
}

# autostart_state: on, login (only once somebody logs in), other (another checkout's), off or none (no user units).
autostart_state() {
  local top
  [ -z "$(units_missing)" ] || { echo none; return; }
  top=$(unit_top)
  if [ -z "$top" ] || ! systemctl --user is-enabled --quiet "$AUTOSTART_UNIT" 2>/dev/null; then echo off
  elif [ "$top" != "$(autostart_top)" ]; then echo other
  elif lingers; then echo on
  else echo login; fi
}

record_line() { # record_line <what> <record>
  local at; at=$(rec_get "$2" at)
  if [ -z "$at" ]; then echo "  $1: none recorded"
  elif [ "$(rec_get "$2" ok)" = 1 ]; then echo "  $1: $(ok ok), $(local_time "$at")"
  else echo "  $1: $(bad failed), $(local_time "$at"): $(rec_get "$2" reason)"; fi
}
autostart_lines() {
  user_manager   # ./stack status calls this one on its own
  case $(autostart_state) in
    on) echo "  $(ok on): the app updates and starts with this PC, nobody logged in" ;;
    login) echo "  $(warn "on, but only once $(id -un) logs in"): sudo loginctl enable-linger $(id -un)" ;;
    other) echo "  $(warn "on for another checkout"): $(unit_top)" ;;
    none) echo "  off: no systemd user units here ($(units_missing))" ;;
    *) echo "  off: after a restart, start the app by hand (./stack autostart on)" ;;
  esac
  record_line "last start with the PC" "$RUN/last-autostart"
  record_line "last update" "$RUN/last-update"
  local dir newest; dir=$(backups_dir)
  newest=$( { ls -1 "$dir" 2>/dev/null | grep -E '^jsw-.*\.dump$' | LC_ALL=C sort | tail -1; } || true)
  echo "  database backups: ${newest:+newest $newest, in }$dir"
}
autostart_status() {
  local state; state=$(autostart_state)
  echo "autostart: $(case $state in on | login) echo on ;; *) echo off ;; esac)"
  autostart_lines
  case $state in on | login) return 0 ;; *) return 1 ;; esac
}

# --- autostart run: what the unit starts --------------------------------------------------------------------------

DOCKER_WAIT_S=${JSW_AUTOSTART_DOCKER_S:-300}
NET_WAIT_S=${JSW_AUTOSTART_NET_S:-120}
RETRY_S=${JSW_AUTOSTART_RETRY_S:-30}
TOP="" NET_KIND="" NET_WHY=""

# probe_origin: whether the code's remote answers: NET_KIND "" (yes), network (nothing answers yet) or access (it
# answered and refused: waiting won't help), and NET_WHY, git's last line.
probe_origin() {
  local said rc=0
  said=$(cd "$TOP" && LC_ALL=C timeout 20 git ls-remote --quiet origin HEAD 2>&1 >/dev/null </dev/null) || rc=$?
  NET_KIND="" NET_WHY=""
  [ "$rc" != 0 ] || return 0
  NET_KIND=access
  [ "$rc" != 124 ] || said="no answer in 20 s"
  ! grep -qiE 'resolve|unreachable|timed out|no answer|refused|no route|temporary failure|could(n.t| not) connect|connection (reset|closed)' <<<"$said" \
    || NET_KIND=network
  NET_WHY=$(grep -v '^[[:space:]]*$' <<<"$said" | grep -vE '^(Please make sure|and the repository exists|fatal: Could not read from remote)' | tail -1 || true)
  NET_WHY=${NET_WHY:-git ls-remote exited $rc}
  return 1
}
lan_here() { [ -z "$LAN" ] || machine_addresses | grep -qxF "$LAN"; }

repos_of_top() {
  local m; echo .
  m=$(sed -n 's/^MEMBERS=//p' "$TOP/stack.d/stack.conf" 2>/dev/null || true)
  [ -z "$m" ] || [ "$m" = none ] || tr ' ' '\n' <<<"$m"
}
heads() { local r; for r in $(repos_of_top); do [ -e "$TOP/$r/.git" ] && echo "$r $(git -C "$TOP/$r" rev-parse HEAD)"; done; return 0; }
# applied: a fingerprint of the migrations the database has, read with no code of the app's (which may not import).
applied() { psql_cf "select md5(string_agg(app || '.' || name, ',' order by app, name)) from django_migrations" 2>/dev/null || true; }

# put_back <heads before>: the repos an update moved, back on the commits they had, with the packages those need. Their
# commits are origin's (the update only fast-forwards) and the checkouts clean (it skips one that isn't), so nothing is
# lost, and the next update tries again. 1 when one can't be moved back.
put_back() {
  local r was now files rc=0
  while read -r r was; do
    now=$(git -C "$TOP/$r" rev-parse HEAD)
    [ "$now" != "$was" ] || continue
    files=$(git -C "$TOP/$r" diff --name-only "$was" "$now")
    git -C "$TOP/$r" reset -q --keep "$was" || { rc=1; continue; }
    log "  $r: back on ${was:0:7}"
    [ "$(readlink -f "$TOP/$r")" != "$ROOT" ] || update_install "$r" "$files" || log "  its packages couldn't be put back"
  done <<<"$1"
  return $rc
}

# try_update: one ./stack update and, when it stopped half-way on an unchanged database, the code put back. Returns 1
# when the network wasn't there, 2 when work was running: both to try again later.
try_update() {
  local rec="$RUN/last-update" was db rc=0 reason
  if ! probe_origin; then
    rec_write "$rec" at "$(now_iso)" ok 0 kind "$NET_KIND" by autostart backup "" \
      reason "$([ "$NET_KIND" = network ] && echo "no network" || echo "the code's remote refused this PC"): $NET_WHY"
    log "not updated: $NET_WHY"
    [ "$NET_KIND" != network ]; return
  fi
  was=$(heads) db=$(applied)
  (cd "$TOP" && JSW_UPDATE_BY=autostart ./stack update) || rc=$?
  case $rc in 3 | 4) return 2 ;; esac
  [ "$(rec_get "$rec" ok)" != 1 ] || return 0
  reason=$(rec_get "$rec" reason)
  case $reason in *"Migrate failed"* | *"Install "*" failed"*)
    if [ "$(heads)" != "$was" ] && [ -n "$db" ] && [ "$(applied)" = "$db" ]; then
      if put_back "$was"; then reason="$reason; this PC is back on the version it had"
      else reason="$reason; the version it had couldn't be put back"; fi
      rec_write "$rec" at "$(rec_get "$rec" at)" ok 0 kind failed reason "$reason" by autostart backup "$(rec_get "$rec" backup)"
    fi ;;
  esac
  [ "$(rec_get "$rec" kind)" != network ]
}

# misfit: why the app must not start on this database; nothing when it may. Behind: a migrate failed part-way (one that
# changed nothing was put back). Ahead: migrated by newer code than this.
misfit() {
  local state backup
  state=$(db_state 2>/dev/null) || return 0   # unreadable: ./stack start says why
  backup=$(rec_get "$RUN/last-update" backup)
  case $(sed -n 's/^fits=//p' <<<"$state") in
    behind)
      case $(rec_get "$RUN/last-update" reason) in *"Migrate failed"*)
        echo "the database no longer fits the code: $(rec_get "$RUN/last-update" reason)${backup:+ (the backup from before: $backup)}" ;;
      esac ;;
    ahead) echo "the database is newer than this code: it has $(sed -n 's/^unknown=//p' <<<"$state")${backup:+ (the last backup: $backup)}" ;;
  esac
}

# start_app: ./stack start, without the LAN listener while its address isn't this PC's yet; how it ended recorded.
start_app() {
  local why rc=0 err
  why=$(misfit)
  if [ -n "$why" ]; then
    rec_write "$RUN/last-autostart" at "$(now_iso)" ok 0 reason "not started: $why"; log "not started: $why"; return 1
  fi
  err=$(mktemp)
  { (cd "$TOP" && JSW_LAN_LATER=$(lan_here || echo 1) ./stack start) 2>&1 | tee "$err"; } && rc=0 || rc=${PIPESTATUS[0]}
  why=""
  [ "$rc" = 0 ] || why=$(update_reason "$rc" /dev/null "$err")
  if [ "$rc" = 0 ] && ! lan_here; then why="started, but its LAN address $LAN isn't this PC's yet: no hub reaches it"; fi
  rm -f "$err"
  rec_write "$RUN/last-autostart" at "$(now_iso)" ok "$([ -z "$why" ] && echo 1 || echo 0)" reason "$why"
  return "$rc"
}

# autostart_run: Docker and Postgres first (the update migrates only a database that runs), then up to NET_WAIT_S for
# the network; the update; the start, whatever the update said, unless the database doesn't fit. A network that comes
# later is waited for: the LAN listener starts and the update is made then. Its log: logs/stack/autostart.log.
autostart_run() {
  mkdir -p "$RUN" "$LOGS"
  exec 9>"$RUN/autostart.lock"
  flock -n 9 || refuse "autostart is running already"
  TOP=$(autostart_top)
  set +e
  # Closed in every child: a service would hold the lock for as long as it runs.
  { autostart_steps; } 9>&-
}
autostart_steps() {
  local i rc=0 since later="" lan_later=""
  echo "its log: $LOGS/autostart.log"   # the journal's one line
  exec >>"$LOGS/autostart.log" 2>&1
  # The workspace's root told this stack its own main checkout; the ./stack this runs is the root's again.
  unset STACK_MAIN_CHECKOUT STACK_INSTANCE_HOME
  since=$(now_iso)
  log "== $since: this PC started: update, then start ($TOP)"
  for ((i = 0; i < DOCKER_WAIT_S; i += 5)); do docker info >/dev/null 2>&1 && break; sleep 5; done
  start_postgres || log "Postgres didn't start: ./stack start says why"
  for ((i = 0; i < NET_WAIT_S; i += 5)); do
    if probe_origin || [ "$NET_KIND" = access ]; then lan_here && break; fi
    sleep 5
  done
  try_update || later=$?
  lan_here || lan_later=1
  start_app || rc=1
  # Later: the address and the update, each once the network allows it (work that runs: asked again every 5 minutes).
  while [ -n "$later$lan_later" ]; do
    if [ "$later" = 2 ] && [ -z "$lan_later" ]; then sleep $((RETRY_S * 10)); else sleep "$RETRY_S"; fi
    if [ -n "$lan_later" ] && lan_here; then
      log "== $(now_iso): $LAN is here"
      lan_later=""; start_app && rc=0
    fi
    [ -n "$later" ] || continue
    # Updated by hand meanwhile.
    if [ "$(rec_get "$RUN/last-update" ok)" = 1 ] && [[ $(rec_get "$RUN/last-update" at) > $since ]]; then later=""; continue; fi
    probe_origin || [ "$NET_KIND" = access ] || continue
    log "== $(now_iso): the network is here"
    try_update; later=$?
    [ "$later" != 0 ] || later=""
    [ $rc = 0 ] || [ -n "$later" ] || { start_app && rc=0; }
  done
  log "== $(now_iso): done"
  return $rc
}

autostart() {
  [ "$MODE" = main ] || refuse "autostart is the main checkout's: an instance never starts with the PC"
  # Asked of the outermost checkout: a member inside a workspace's worktree is, to git, a main checkout of its own.
  local top; top=$(autostart_top)
  [ "$(readlink -f "$(main_worktree "$top")")" = "$top" ] \
    || refuse "autostart is for the main checkout ($(main_worktree "$top")); $top is a worktree"
  user_manager
  case ${1:-status} in
    on) autostart_on ;;
    off) autostart_off ;;
    status) autostart_status ;;
    run) autostart_run ;;
    *) refuse "autostart takes on, off or status" ;;
  esac
}
