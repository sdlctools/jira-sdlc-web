# stack.d/lib.sh: the helpers ./stack uses (sourced, never run). Nothing here knows
# the app's services: their names, ports and commands are in ./stack and
# stack.d/resources.conf. Copied from controlfreak@ada8bed: stack.d/lib.sh, then owned here.

if [ -t 2 ]; then C_B='\033[1m' C_OK='\033[32m' C_WARN='\033[33m' C_BAD='\033[31m' C_0='\033[0m'
else C_B='' C_OK='' C_WARN='' C_BAD='' C_0=''; fi
b() { printf "${C_B}%s${C_0}" "$*"; }
ok() { printf "${C_OK}%s${C_0}" "$*"; }
warn() { printf "${C_WARN}%s${C_0}" "$*"; }
bad() { printf "${C_BAD}%s${C_0}" "$*"; }

# Progress goes to stderr; stdout is kept for what a caller reads (the URLs line, a report).
log() { printf '%s\n' "$*" >&2; }
refuse() { log "refused: $*"; exit 2; }

# step NAME COMMAND...: run one named step of a verb. The markers (stack contract 4) say which
# step failed: "::step::NAME" before it, "::step-failed::NAME (exit CODE)" if it fails, and the
# verb then ends with the step's exit code. The command runs in a subshell with `set -e`, so
# any failing line inside it fails the step; a step can't set variables for the next one.
step() {
  local name=$1 rc
  shift
  printf '::step::%s\n' "$name" >&2
  set +e
  ( set -e; "$@" )
  rc=$?
  set -e
  if [ "$rc" -ne 0 ]; then
    printf '::step-failed::%s (exit %s)\n' "$name" "$rc" >&2
    exit "$rc"
  fi
}

# read_conf FILE: set each KEY=value of FILE as a shell variable. Only comments, blank lines
# and KEY=value lines (KEY in capitals; the value without spaces, quotes, `$` or backslashes)
# are accepted; anything else refuses, so ./stack and the app always read the same values.
read_conf() {
  local file=$1 line n=0
  [ -f "$file" ] || refuse "$file is missing"
  while IFS= read -r line || [ -n "$line" ]; do
    n=$((n + 1))
    case $line in '' | '#'*) continue ;; esac
    [[ $line =~ ^([A-Z][A-Z0-9_]*)=([^[:space:]\"\'\$\`\\]*)$ ]] \
      || refuse "$file line $n is not a plain KEY=value: $line"
    printf -v "${BASH_REMATCH[1]}" '%s' "${BASH_REMATCH[2]}"
  done <"$file"
}

# --- the instance ranges (stack contract 4) ---------------------------------------------------------
# ISSUE_RANGE, PLAYGROUND_RANGE, JOB_RANGE and TRIAL_RANGE are <first>-<last>, each an aligned power-of-two block
# (its size a power of two, <first> a multiple of it: with SUBNET each kind is one CIDR), within 1-1000, not
# overlapping; the highest N's ports fit the block (N * PORTS_PER_INSTANCE <= PORT_COUNT) and, with SUBNET, it is 254
# at most (<a.b>.N.0/24). Numbers in no range are spare.

RANGE_KEYS="ISSUE_RANGE PLAYGROUND_RANGE JOB_RANGE TRIAL_RANGE"

# aligned_near <first> <last>: the nearest aligned block, for a refusal: the largest one inside the range (it never
# reaches into a neighbour's numbers, nor 0).
aligned_near() {
  local lo=$1 hi=$2 size=1 start
  while [ $((size * 2)) -le $((hi - lo + 1)) ]; do size=$((size * 2)); done
  while [ "$size" -ge 1 ]; do
    start=$(((lo + size - 1) / size * size)); [ "$start" -gt 0 ] || start=$size
    [ $((start + size - 1)) -le "$hi" ] && { echo "$start-$((start + size - 1))"; return 0; }
    size=$((size / 2))
  done
}

# check_ranges: refuse (exit 2) a resources.conf whose ranges are missing, malformed, misaligned, overlapping or
# don't fit.
check_ranges() {
  local k v lo hi size top=0 seen="" other olo ohi
  for k in $RANGE_KEYS; do
    v=${!k:-}
    [[ $v =~ ^([1-9][0-9]{0,3})-([1-9][0-9]{0,3})$ ]] && lo=${BASH_REMATCH[1]} hi=${BASH_REMATCH[2]} \
      && [ "$lo" -le "$hi" ] && [ "$hi" -le 1000 ] \
      || refuse "$k in stack.d/resources.conf must be <first>-<last>, an aligned block within 1-1000 (got '$v')"
    size=$((hi - lo + 1))
    [ $((size & (size - 1))) = 0 ] && [ $((lo % size)) = 0 ] \
      || refuse "$k ($v) in stack.d/resources.conf isn't an aligned power-of-two block (a power of two of numbers, starting on a multiple of it): the nearest is $(aligned_near "$lo" "$hi")"
    for other in $seen; do
      olo=${other#*:} ohi=${olo#*-} olo=${olo%-*}
      [ "$hi" -lt "$olo" ] || [ "$lo" -gt "$ohi" ] \
        || refuse "$k ($v) overlaps ${other%%:*} ($olo-$ohi) in stack.d/resources.conf: make the ranges disjoint"
    done
    seen="$seen $k:$lo-$hi"
    [ "$hi" -le "$top" ] || top=$hi
  done
  if [ -n "${PORT_BASE:-}" ]; then
    [[ ${PORT_COUNT:-} =~ ^[0-9]+$ && ${PORTS_PER_INSTANCE:-} =~ ^[0-9]+$ ]] \
      || refuse "PORT_COUNT and PORTS_PER_INSTANCE must be set with PORT_BASE in stack.d/resources.conf"
    [ $((top * PORTS_PER_INSTANCE)) -le "$PORT_COUNT" ] \
      || refuse "the highest instance, $top, needs $((top * PORTS_PER_INSTANCE)) ports but PORT_COUNT is $PORT_COUNT: lower the ranges or raise PORT_COUNT"
  fi
  [ -z "${SUBNET:-}" ] || [ "$top" -le 254 ] \
    || refuse "with SUBNET, an instance gets <a.b>.N.0/24, so the highest N is 254 (the ranges reach $top): lower them"
}

# in_ranges N: N is in one of the ranges (check_ranges first).
in_ranges() {
  local k v
  for k in $RANGE_KEYS; do
    v=${!k}
    [ "$1" -ge "${v%-*}" ] && [ "$1" -le "${v#*-}" ] && return 0
  done
  return 1
}

# --- ./stack's own numbers (stack contract 4, JSW-133): --instance auto -------------------------------------------
# From the stack plugin's example (plugins/stack/skills/_shared/examples/vite-spa/stack.d/lib.sh), then owned here.
# STATE_DIR (~/.local/state/<NAME_PREFIX>, set by ./stack after read_conf) holds every instance's home, and N's home's
# owner file is the one record that N is in use. A function that refuses exits its command substitution: call each as
# `x=$(f …) || exit $?`.

# checkout_of DIR: the checkout a caller runs ./stack from: the workspace's worktree when DIR is a member in one.
checkout_of() {
  local top
  top=$(git -C "$1" rev-parse --show-superproject-working-tree 2>/dev/null || true)
  readlink -f "${top:-$1}"
}

# take_owner HOME CHECKOUT: record CHECKOUT as HOME's owner; 1 when it has one. The file is written whole beside, then
# linked in (ln refuses one that exists: of two checkouts racing for one N, one wins), so a crash leaves none or a whole
# one. An empty one is an older ./stack's, which made it first and wrote it next: waited for briefly, then it crashed
# there and N is free. Each taker adds its line to that one, and the first line is the owner.
take_owner() {
  local f="$1/owner" new i rc=1
  new=$(mktemp "$1/.owner.XXXXXX") || return 1
  printf '%s\n' "$2" >"$new"
  if [ ! -s "$new" ]; then :   # a full disk
  elif ln "$new" "$f" 2>/dev/null || ( set -C; cat "$new" >"$f" ) 2>/dev/null; then rc=0   # no hard links there: set -C
  else
    for i in 1 2 3 4 5 6 7 8 9 10; do [ ! -s "$f" ] || break; sleep 0.05; done
    if [ ! -s "$f" ] && cat "$new" >>"$f" && [ "$(head -1 "$f")" = "$2" ]; then rc=0; fi
  fi
  rm -f "$new"
  return $rc
}

# owner_at N: the checkout N's owner file names; nothing when it has none. An owner file that exists but is still empty
# is an older ./stack's take in flight, or one that crashed there (take_owner): read again, briefly.
owner_at() {
  local f="$STATE_DIR/i$1/owner" o="" i
  for i in 1 2 3 4 5 6 7 8 9 10; do
    [ -e "$f" ] || return 0
    o=$(head -1 "$f" 2>/dev/null || true)
    [ -z "$o" ] || { printf '%s' "$o"; return 0; }
    sleep 0.05
  done
}

# held_by CHECKOUT: every N whose owner file names CHECKOUT, ascending, one per line.
held_by() {
  local f n
  for f in "$STATE_DIR"/i*/owner; do
    [ -f "$f" ] && [ "$(head -1 "$f" 2>/dev/null)" = "$1" ] || continue
    n=${f%/owner}; n=${n##*/i}
    [[ $n =~ ^[0-9]+$ ]] && printf '%s\n' "$n"
  done | sort -n
}

# held_instance DIR: the one N DIR's checkout holds (stdout; nothing when none). Several refuse: which one is its
# instance is a person's call.
held_instance() {
  local h
  h=$(held_by "$(checkout_of "$1")")
  case $(grep -c . <<<"$h") in
    0 | 1) printf '%s' "$h" ;;
    *) refuse "this checkout holds several instances ($(paste -sd' ' - <<<"$h")): tear down the one it doesn't use (./stack teardown --instance N)" ;;
  esac
}

# auto_instance KIND DIR: DIR's checkout's N, the one it holds, else the lowest free N of KIND's range (issue:
# ISSUE_RANGE, job: JOB_RANGE), recorded by its owner file (take_owner: of two checkouts racing for one N, one
# wins and the other tries the next). Two runs of one checkout at once end on one N, with no lock: both walk the
# range upwards, so after a take the lowest N the checkout owns is its N, and the one taken, when it isn't that one, is
# released. A full range refuses (exit 2), recording nothing.
auto_instance() {
  local kind=$1 me n c lo hi range
  me=$(checkout_of "$2")
  n=$(held_instance "$2") || exit $?
  [ -z "$n" ] || { printf '%s' "$n"; return 0; }
  case $kind in
    issue) range=$ISSUE_RANGE ;;
    job) range=$JOB_RANGE ;;
    '') refuse "--instance auto needs --kind issue|job: this checkout holds no instance yet" ;;
    *) refuse "--kind must be issue or job (got '$kind')" ;;
  esac
  lo=${range%-*} hi=${range#*-}
  for ((n = lo; n <= hi; n++)); do
    mkdir -p "$STATE_DIR/i$n" && chmod 700 "$STATE_DIR/i$n" 2>/dev/null || refuse "can't make $STATE_DIR/i$n"
    if take_owner "$STATE_DIR/i$n" "$me"; then
      for ((c = lo; c < n; c++)); do
        [ "$(owner_at "$c")" = "$me" ] && { rm -f "$STATE_DIR/i$n/owner"; n=$c; break; }
      done
      log "instance $n: this checkout's ($kind)"
      printf '%s' "$n"; return 0
    fi
    [ "$(owner_at "$n")" != "$me" ] || { printf '%s' "$n"; return 0; }   # a run of this checkout took it meanwhile
  done
  refuse "full: no free instance in the $kind range $range: tear down one that is done (./stack teardown --instance N)"
}

# The members (stack contract 4): stack.d/stack.conf's MEMBERS, read by stack.d/main.sh's members (the stack plugin's
# reader, copied unchanged), never here.

# a directory that exists and is not a symlink
real_dir() { [ -n "$1" ] && [ -d "$1" ] && [ ! -L "$1" ]; }

# --- services by PID file -----------------------------------------------------------------------
# Each service runs detached in its own process group (setsid), with $RUN/<name>.pid (and .start) and
# $LOGS/<name>.log, so stopping it reaches every child, and nothing else. ./stack sets RUN and LOGS.

# --- which processes are a service's (one block, the same in every stack.d/lib.sh that reads these files) ---------
# $RUN/<name>.pid holds the first process's number, alone (an older lib.sh reads it too); it is its group's number as
# well (setsid). $RUN/<name>.start holds that number and when the process started: numbers are used again, after a crash
# or a restart of the PC, and a process that started at another time isn't the service. When the first process is gone and
# others of its group run on (a killed restart loop's worker), they are the service if one of them has STACK_PID_FILE in
# its environment, which launch sets and children inherit. A PID file with no .start of its own number (an older lib.sh
# wrote it) can't be checked so: written since this PC started, the group with its number is taken for the service.
PROC_DIR=/proc   # a check points it elsewhere, for a system without one (macOS: ps is asked)

pid_of() { cat "$RUN/$1.pid" 2>/dev/null || true; }
has_proc() { [ -r "$PROC_DIR/self/stat" ]; }

# started_at PID: when it started, to compare with another reading (this start of the PC and its clock ticks since; ps's
# date with no /proc); nothing when it is gone.
started_at() {
  local s
  if has_proc; then
    s=$(cat "$PROC_DIR/$1/stat" 2>/dev/null) || return 0
    # The fields after the command, which may hold spaces and brackets: from the third, so the 22nd is the 20th.
    # shellcheck disable=SC2086
    set -- ${s##*\) }
    [ $# -ge 20 ] || return 0
    printf '%s %s' "$(cat "$PROC_DIR/sys/kernel/random/boot_id" 2>/dev/null || true)" "${20}"
  else
    LC_ALL=C TZ=UTC0 ps -o lstart= -p "$1" 2>/dev/null || true
  fi
}

# service_mark NAME: what launch puts in the environment of NAME's processes.
service_mark() { printf 'STACK_PID_FILE=%s/%s.pid' "$(cd "$RUN" && pwd -P)" "$1"; }

# marked_group NAME GROUP: a process of GROUP has NAME's mark.
marked_group() {
  local mark group=$2 f s
  mark=$(service_mark "$1")
  if has_proc; then
    for f in "$PROC_DIR"/[0-9]*; do
      { IFS= read -r s <"$f/stat"; } 2>/dev/null || continue
      # shellcheck disable=SC2086
      set -- ${s##*\) }   # its group: the 5th field, the 3rd after the command
      [ "${3:-}" = "$group" ] || continue
      { tr '\0' '\n' <"$f/environ"; } 2>/dev/null | grep -xF -e "$mark" >/dev/null && return 0
    done
    return 1
  fi
  ps -A -o pgid= -o pid= 2>/dev/null | awk -v g="$group" '$1 == g { print $2 }' \
    | while read -r f; do ps eww -o command= -p "$f" 2>/dev/null || true; done | grep -F -e "$mark" >/dev/null
}

# from_this_boot FILE: written since this PC started. A PID file from before names a process that is gone.
from_this_boot() {
  local boot
  boot=$(awk '/^btime /{print $2}' /proc/stat 2>/dev/null || true)
  [ -z "$boot" ] || [ "$(stat -c %Y "$1" 2>/dev/null || echo 0)" -ge "$boot" ]
}

# alive NAME: the service launch started runs, its first process or what is left of its group.
alive() {
  local pid was now
  pid=$(pid_of "$1")
  [[ $pid =~ ^[1-9][0-9]*$ ]] && [ "$pid" != 1 ] || return 1   # never kill's "every process" (-1) nor "this group" (0)
  was=$(cat "$RUN/$1.start" 2>/dev/null || true)
  if [ "${was%% *}" != "$pid" ]; then
    from_this_boot "$RUN/$1.pid" && kill -0 -- "-$pid" 2>/dev/null
    return
  fi
  now=$(started_at "$pid")
  if [ -n "$now" ]; then [ "$pid $now" = "$was" ]; return; fi
  # No number is given out while a group has it, so a group left there is the service's, or a later one's like it.
  kill -0 -- "-$pid" 2>/dev/null && marked_group "$1" "$pid"
}

# group_left PID: any process left in PID's process group (launch makes PID its leader), or PID itself.
group_left() { kill -0 -- "-$1" 2>/dev/null || kill -0 "$1" 2>/dev/null; }

# record_pid NAME PID, forget_pid NAME: the two files. The .start first: a PID file is never read without its own.
record_pid() { printf '%s %s\n' "$2" "$(started_at "$2")" >"$RUN/$1.start" && printf '%s\n' "$2" >"$RUN/$1.pid"; }
forget_pid() { rm -f "$RUN/$1.pid" "$RUN/$1.start"; }

# running_line NAME: how a service that runs already is told.
running_line() {
  local pid; pid=$(pid_of "$1")
  if kill -0 "$pid" 2>/dev/null; then printf '%s: already running (pid %s)' "$1" "$pid"
  else printf '%s: already running, but its first process (pid %s) is gone: stop it, then start it again' "$1" "$pid"; fi
}
# --- end of the block ---------------------------------------------------------------------------------------------

# launch NAME DIR COMMAND...: start COMMAND detached in DIR, its output appended to its log
launch() {
  local name=$1 dir=$2
  shift 2
  mkdir -p "$RUN" "$LOGS"
  ( export "$(service_mark "$name")"; cd "$dir" && exec setsid "$@" >>"$LOGS/$name.log" 2>&1 </dev/null ) &
  record_pid "$name" $!
  log "  $name: started (pid $!)"
}

# stop_svc NAME: TERM its process group, KILL after 30 s. It returns once the whole group is gone, not only its first
# process (a Dagster run worker still shutting down would otherwise be left, JSW-27): bounded, 5 s more after the KILL.
stop_svc() {
  local name=$1 pid
  pid=$(pid_of "$name")
  if ! alive "$name"; then
    forget_pid "$name"
    if [[ $pid =~ ^[1-9][0-9]+$ ]] && group_left "$pid"; then
      log "  $name: not running (what has its old number, $pid, isn't known as its own: left alone)"
    else log "  $name: not running"; fi
    return 0
  fi
  kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
  for _ in $(seq 60); do group_left "$pid" || break; sleep 0.5; done
  if group_left "$pid"; then
    kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null || true
    for _ in $(seq 10); do group_left "$pid" || break; sleep 0.5; done
    log "  $name: killed (didn't stop in 30 s)"
  else
    log "  $name: stopped"
  fi
  forget_pid "$name"
}

# --- ports and HTTP -----------------------------------------------------------------------------

# port_lines ADDR PORT: listeners on PORT that clash with a service bound to ADDR (the same
# address, or a wildcard; for 127.0.0.1 also the IPv6 loopback).
port_lines() {
  local addr=$1 port=$2
  ss -ltnpH "sport = :$port" 2>/dev/null | awk -v want="$addr" '{
    a = $4; sub(/:[0-9]+$/, "", a)
    if (a == want || a ~ /^(0\.0\.0\.0|\*|\[::\])$/) print
    else if (want == "127.0.0.1" && a ~ /^(\[::1\]|\[::ffff:127\.0\.0\.1\])$/) print
  }'
}
port_pid() { { port_lines "$1" "$2" | grep -oE 'pid=[0-9]+' | head -1 | cut -d= -f2; } || true; }
port_up() { port_lines "$1" "$2" | grep -q .; }
cmd_of() { ps -p "$1" -o args= 2>/dev/null | cut -c1-90 || true; }

http_code() { curl -s -o /dev/null -w '%{http_code}' --max-time 2 "$1" 2>/dev/null || true; }

# wait_http NAME URL WANT: up to 60 s for an HTTP answer (WANT = a code, or "any")
wait_http() {
  local name=$1 url=$2 want=$3 code i
  for i in $(seq 120); do
    code=$(http_code "$url")
    if { [ "$want" = any ] && [ -n "$code" ] && [ "$code" != 000 ]; } || [ "$code" = "$want" ]; then
      log "  $name: answers ($code) $url"
      return 0
    fi
    alive "$name" || { log "  $name: exited, see $LOGS/$name.log"; return 1; }
    sleep 0.5
  done
  log "  $name: no HTTP answer on $url within 60 s, see $LOGS/$name.log"
  return 1
}
