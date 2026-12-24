# stack.d/main.sh: the main checkout's verbs of the stack contract (version 4): clone, discard and update.
# Sourced by ./stack after lib.sh and read_conf, never run. Generic: git, the members (stack.d/stack.conf's MEMBERS,
# read by the stackconf_read block below, the stack plugin's one reader; each member's own stack.conf for its base;
# .gitmodules for each one's submodule name) and the instance verbs; a project
# copies it unchanged. What only the project knows, update asks of ./stack:
#
#   SERVICES                         its services, in start order (a restart's order)
#   update_needs <repo> <files>      the services the change needs restarted, space-separated on stdout
#                                    (<repo> is . or a member's path; <files> the changed paths, one per line)
#   update_install <repo> <files>    install what the change brings (dependencies); report on stderr; 1 failed
#   update_migrate                   migrate the main checkout's data; report on stderr; 1 failed (nothing: return 0)
#   update_running <svc>             0 when <svc> runs from the main checkout (./stack's own PID file)
#   update_busy <svc>                what <svc> runs that a restart would kill, on stdout: 0 idle, 3 busy, 4 can't tell
#   update_restart <svc>             restart <svc> in the main checkout; 1 failed
#
# Each verb's progress goes to stderr, with the contract's step markers; its last stdout line is its JSON. ./stack
# calls main_verb <verb> <args…> when the verb is clone, discard or update. Needs HERE (the checkout ./stack is in),
# INSTANCE (set when --instance was given), NAME_PREFIX and PLAYGROUND_RANGE (read_conf), main_worktree and
# refuse (lib.sh); members is its own (below, stack contract 4).

# js <text>: a JSON string.
js() { local s=${1//\\/\\\\}; s=${s//\"/\\\"}; s=${s//$'\t'/ }; printf '"%s"' "${s//$'\n'/ }"; }
mark() { printf '::step::%s\n' "$1" >&2; }
mark_failed() { printf '::step-failed::%s (exit %s)\n' "$1" "$2" >&2; }

# The instance homes (i<N>/owner names its checkout): the contract's ~/.local/state/<NAME_PREFIX>, as ./stack's
# --instance reads them (never XDG_STATE_HOME: every reader must look in one place).
MAIN_STATE="$HOME/.local/state/$NAME_PREFIX"
PG_NAME_RE='^[a-z0-9]+(-[a-z0-9]+)*$'

# --- stack.d/stack.conf (stack contract 4) -------------------------------------------------------------------------
# One block, byte-identical in every copy (the stack plugin's _stack.sh, its example's stack.d/main.sh, its release.sh,
# jira-sdlc's _jst_config.sh); its cases: the stack plugin's skills/_shared/contracts/stack-conf.txt. bash 3.2 and
# set -eu safe.
# stackconf_read <file> <label>: SC_MEMBERS, SC_BASE, SC_PROD, SC_BUMP and SC_RELEASE (lists space-separated, empty for
# none) from a repo's stack.d/stack.conf; return 1, SC_ERR naming <label> and the fix, when the file is missing or isn't
# the contract's: KEY=value lines and # comments, the five keys each once and no other.
stackconf_read() {
  local file=$1 label=$2 line n=0 k v w seen=" " list IFS=' '
  SC_MEMBERS="" SC_BASE="" SC_PROD="" SC_BUMP="" SC_RELEASE="" SC_ERR=""
  if [ ! -f "$file" ]; then
    SC_ERR="no $label: it records the repo's members, branches and release (stack contract 4); run /stack:survey"
    return 1
  fi
  if [ ! -r "$file" ]; then SC_ERR="$label can't be read"; return 1; fi
  while IFS= read -r line || [ -n "$line" ]; do
    n=$((n + 1))
    case $line in *[![:space:]]*) ;; *) continue ;; esac
    w=${line#"${line%%[![:space:]]*}"}
    case $w in '#'*) continue ;; esac
    k=${line%%=*} v=${line#*=}
    case $line in *=*) ;; *) k="" ;; esac
    case $k in ''|[![:upper:]]*|*[![:upper:][:digit:]_]*) SC_ERR="$label:$n is not KEY=value: $line"; return 1 ;; esac
    case $v in
      ''|' '*|*' '|*'  '*|*[\"\'\$\`\\]*|*$'\t'*|*$'\r'*)
        SC_ERR="$label:$n: $k's value is empty or has quotes, \$, backquotes, backslashes or stray spaces (a list: single spaces; empty: none)"
        return 1 ;;
    esac
    case $seen in *" $k "*) SC_ERR="$label:$n: $k is set twice"; return 1 ;; esac
    seen="$seen$k "
    case $k in
      MEMBERS|RELEASE_MEMBERS)
        list=""
        case $v in *[![:alnum:]._/\ -]*) SC_ERR="$label:$n: $k: '$v' isn't a list of members' relative paths"; return 1 ;; esac
        if [ "$v" != none ]; then
          for w in $v; do
            case $w in
              none) SC_ERR="$label:$n: $k is 'none' or a list, not both"; return 1 ;;
              /*|*/|*//*|.|..|./*|../*|*/.|*/..|*/./*|*/../*)
                SC_ERR="$label:$n: $k: '$w' isn't a member's relative path"; return 1 ;;
            esac
            case " $list " in *" $w "*) SC_ERR="$label:$n: $k names $w twice"; return 1 ;; esac
            list="${list:+$list }$w"
          done
        fi
        if [ "$k" = MEMBERS ]; then SC_MEMBERS=$list; else SC_RELEASE=$list; fi ;;
      BASE_BRANCH|PRODUCTION_BRANCH)
        case $v in
          *[![:alnum:]._/-]*|[![:alnum:]]*|*/|*.|*..*|*//*|*.lock|*/.*)
            SC_ERR="$label:$n: $k: '$v' isn't a branch name"; return 1 ;;
        esac
        if [ "$k" = BASE_BRANCH ]; then SC_BASE=$v; else SC_PROD=$v; fi ;;
      RELEASE_BUMP)
        case $v in patch|minor|major) SC_BUMP=$v ;; *) SC_ERR="$label:$n: RELEASE_BUMP is patch, minor or major, not '$v'"; return 1 ;; esac ;;
      *) SC_ERR="$label:$n: $k isn't a stack.conf key (MEMBERS, BASE_BRANCH, PRODUCTION_BRANCH, RELEASE_BUMP, RELEASE_MEMBERS)"; return 1 ;;
    esac
  done < "$file"
  for k in MEMBERS BASE_BRANCH PRODUCTION_BRANCH RELEASE_BUMP RELEASE_MEMBERS; do
    case $seen in *" $k "*) ;; *) SC_ERR="$label sets no $k (stack contract 4: all five keys; /stack:survey writes them)"; return 1 ;; esac
  done
  if [ "$SC_BASE" = "$SC_PROD" ]; then
    SC_ERR="$label: BASE_BRANCH and PRODUCTION_BRANCH are both '$SC_BASE': they are two branches"; return 1
  fi
  for w in $SC_RELEASE; do
    case " $SC_MEMBERS " in *" $w "*) ;; *) SC_ERR="$label: RELEASE_MEMBERS names $w, which MEMBERS doesn't"; return 1 ;; esac
  done
  return 0
}
# --- end of the stack.conf block ------------------------------------------------------------------------------------

# --- the members (stack contract 4): stack.d/stack.conf's MEMBERS, the survey's decision ---------------------------
# members: the member repos' paths, one per line; nothing for a single repo (MEMBERS=none). No stack.conf, or one that
# isn't the contract's, refuses: the members are decided once, by the survey, and read from there by every reader.
members() {
  stackconf_read "$HERE/stack.d/stack.conf" stack.d/stack.conf || refuse "$SC_ERR"
  [ -z "$SC_MEMBERS" ] || tr ' ' '\n' <<<"$SC_MEMBERS"
  return 0
}

# main_members: the members, read once by main_verb (MAIN_MEMBERS): the survey decided them, in stack.d/stack.conf.
MAIN_MEMBERS=""
main_members() { [ -z "$MAIN_MEMBERS" ] || printf '%s\n' "$MAIN_MEMBERS"; }
# main_submodules: every submodule path in .gitmodules, the members and the rest (a vendored library). Only discard reads
# them: whatever a playground holds goes with it, so what it would lose is counted in every one of them.
main_submodules() { git -C "$HERE" config -f "$HERE/.gitmodules" --get-regexp '\.path$' 2>/dev/null | awk '{print $2}'; }
main_checked_out() { [ -e "$HERE/$1/.git" ]; }
# main_member_name <path>: the member's submodule name in .gitmodules. git keys a member by its name, not its path: its
# settings and its git dir (modules/<name>).
main_member_name() {
  git -C "$HERE" config -f "$HERE/.gitmodules" --get-regexp '^submodule\..*\.path$' 2>/dev/null \
    | awk -v p="$1" '$2 == p { k = $1; sub(/^submodule\./, "", k); sub(/\.path$/, "", k); print k; exit }'
}

main_only() {
  [ -z "${INSTANCE:-}" ] || refuse "$1 is for the main checkout; it takes no --instance"
  [ "$(readlink -f "$(main_worktree "$HERE")")" = "$(readlink -f "$HERE")" ] \
    || refuse "$1 is for the main checkout ($(main_worktree "$HERE")); this is a worktree"
}

pg_name() {
  [ -n "$1" ] || refuse "usage: ./stack $2 <name>"
  [[ $1 =~ $PG_NAME_RE ]] && [ "${#1}" -le 50 ] \
    || refuse "invalid name '$1': lowercase letters, digits and single hyphens, starting and ending with a letter or digit, 50 characters at most"
}

# main_worktrees_dir: STACK_WORKTREES_DIR, else WORKTREES_DIR (relative to the main checkout), else <main checkout>-worktrees.
main_worktrees_dir() {
  local d=${STACK_WORKTREES_DIR:-${WORKTREES_DIR:-}}
  [ -n "$d" ] || d="$HERE-worktrees"
  case $d in /*) ;; *) d="$HERE/$d" ;; esac
  printf '%s' "$d"
}

# main_instance_of <path>: the N whose home's owner file names it, if any. main_free_n [after]: PLAYGROUND_RANGE's
# lowest N above <after> with no owner file (one left empty by a crash is none: bootstrap takes it).
main_instance_of() {
  local f real
  real=$(readlink -f "$1" 2>/dev/null || echo "$1")
  for f in "$MAIN_STATE"/i*/owner; do
    [ -f "$f" ] && [ "$(head -1 "$f")" = "$real" ] && { f=${f%/owner}; echo "${f##*/i}"; return 0; }
  done
  return 0
}
main_free_n() {
  local n lo=${PLAYGROUND_RANGE%-*} hi=${PLAYGROUND_RANGE#*-}
  for ((n = lo; n <= hi; n++)); do
    [ "$n" -gt "${1:-0}" ] && [ ! -s "$MAIN_STATE/i$n/owner" ] && { echo "$n"; return 0; }
  done
  return 1
}

# main_remote_has <dir> <branch>: 0 origin has it, 1 not, 2 can't tell.
main_remote_has() {
  local rc=0
  git -C "$1" ls-remote --exit-code --heads origin "refs/heads/$2" >/dev/null 2>&1 || rc=$?
  case $rc in 0) return 0 ;; 2) return 1 ;; *) return 2 ;; esac
}

# --- clone <name> [--base <b>] ----------------------------------------------------------------------------------

# main_make <base> <branch> <worktree>: the worktree on <branch> from origin/<base>, then each member on it from
# origin/<its base>: its own stack.d/stack.conf's BASE_BRANCH, at the commit <base> pins (stack contract 4; no
# fallback). 1 at the first failure (the caller takes it all back).
main_make() {
  local base=$1 branch=$2 wt=$3 m mb
  git -C "$HERE" fetch -q origin "+refs/heads/$base:refs/remotes/origin/$base" || return 1
  MAIN_ADDED=1   # from here a failure has things of this clone's own to take back (main_unmake)
  git -C "$HERE" worktree add -q --no-track -b "$branch" "$wt" "refs/remotes/origin/$base" || return 1
  # The members only: a submodule that isn't one stays uninitialised, as the contract leaves it (a stack that needs a
  # vendored one checks it out itself).
  [ -z "$MAIN_MEMBERS" ] || git -C "$wt" submodule update -q --init --recursive -- $(main_members) || return 1
  for m in $(main_members); do
    stackconf_read "$wt/$m/stack.d/stack.conf" "$m/stack.d/stack.conf" || { echo "stack: $SC_ERR" >&2; return 1; }
    mb=$SC_BASE
    git -C "$wt/$m" fetch -q origin "+refs/heads/$mb:refs/remotes/origin/$mb" || return 1
    git -C "$wt/$m" switch -q --no-track -c "$branch" "refs/remotes/origin/$mb" || return 1
  done
}

main_clone() {
  local name="" base="" wtdir wt branch m n rc after p
  while [ $# -gt 0 ]; do
    case $1 in
      --base) [ $# -ge 2 ] || refuse "--base needs a branch"; base=$2; shift 2 ;;
      -*) refuse "clone: unknown option $1 (./stack clone <name> [--base <b>])" ;;
      *) [ -z "$name" ] || refuse "clone takes one name"; name=$1; shift ;;
    esac
  done
  pg_name "$name" clone
  branch="playground/$name"
  [ -n "$base" ] || base=$(git -C "$HERE" branch --show-current)
  [ -n "$base" ] || refuse "the main checkout is on a detached HEAD: pass --base <b>"
  wtdir=$(main_worktrees_dir)
  [ -d "$wtdir" ] || refuse "the worktrees folder $wtdir doesn't exist: create it, or set STACK_WORKTREES_DIR (or WORKTREES_DIR in stack.d/resources.conf)"
  wt="$wtdir/worktree-playground-$name"
  [ ! -e "$wt" ] || refuse "$wt already exists: pick another name, or discard that playground"
  # A path git still lists (an older worktree whose folder was deleted: a converted playground, an issue's) is refused
  # before anything is made: git would refuse the add anyway, after making the branch, and the worktree there, with
  # its members' git dirs and their commits, isn't this clone's to remove.
  p=$(main_listed_at "$wt") || refuse "can't read git's worktree list: nothing made"
  [ -z "$p" ] || refuse "git still lists a worktree at $wt ($(sed -n 1p <<<"$p"), its folder gone): it isn't this clone's; pick another name, or remove that worktree first (git worktree list)"
  for m in . $(main_members); do
    [ "$m" = . ] || main_checked_out "$m" || refuse "$m isn't checked out in the main checkout (git submodule update --init $m)"
    ! git -C "$HERE/$m" show-ref -q --verify "refs/heads/$branch" || refuse "the branch $branch already exists in $m"
    rc=0; main_remote_has "$HERE/$m" "$branch" || rc=$?
    case $rc in 0) refuse "the branch $branch already exists on $m's origin" ;; 2) refuse "can't read $m's origin" ;; esac
  done
  n=$(main_free_n) || refuse "no free instance in PLAYGROUND_RANGE $PLAYGROUND_RANGE: discard a playground first"

  # The worktree, then each member on the branch from origin/<its own stack.conf's base>; a failure takes it all back.
  mark "Make the worktree"
  MAIN_ADDED=""
  if ! main_make "$base" "$branch" "$wt" >&2; then
    main_unmake "$wt" "$branch"; mark_failed "Make the worktree" 1; return 1
  fi
  # The instance: its bootstrap records N (the owner file). Only N held by another checkout (bootstrap's exit 3, its
  # owner file naming someone else: taken since main_free_n read it) moves on to the next free N; any other failure,
  # a step's own exit 3 too, ends the clone on that N (its owner file, if made, is the playground's: discard removes it).
  # Every N taken meanwhile: nothing of the playground's is anywhere yet (those bootstraps touched nothing), so the
  # worktree is taken back and the clone refused, as with no free N at the start.
  while :; do
    mark "Bootstrap instance $n"
    rc=0; (cd "$wt" && ./stack bootstrap --instance "$n") >&2 || rc=$?
    [ "$rc" = 3 ] && main_held_by_other "$n" "$wt" || break
    log "instance $n was taken meanwhile by $(head -1 "$MAIN_STATE/i$n/owner" 2>/dev/null): trying the next free one"
    after=$n; n=$(main_free_n "$after") || {
      main_unmake "$wt" "$branch"
      refuse "no free instance in PLAYGROUND_RANGE $PLAYGROUND_RANGE (every one was taken meanwhile): nothing made, discard a playground first"
    }
  done
  [ "$rc" = 0 ] || mark_failed "Bootstrap instance $n" "$rc"
  printf '{"playground": {"name": %s, "path": %s, "branch": %s, "instance": %s}}\n' \
    "$(js "$name")" "$(js "$wt")" "$(js "$branch")" "$n"
  [ "$rc" = 0 ] || return 1
}

# main_unmake <worktree> <branch>: take back what this clone's own `git worktree add` made, nothing else (nothing was
# pushed): the worktree there, with its members' git dirs, and the branch. A clone that failed before the add (its
# fetch) made nothing. Its entry is its own: main_clone refused a path git already listed, and a folder there. Never a
# blanket `git worktree prune` (see discard).
MAIN_ADDED=""
main_unmake() {
  local admin p
  [ -n "$MAIN_ADDED" ] || return 0
  p=$(main_listed_at "$1") || return 0   # can't tell what is there: touch nothing
  if [ -n "$p" ]; then
    if ! git -C "$HERE" worktree remove --force "$1" >/dev/null 2>&1; then
      admin=$(main_admin_of "$(sed -n 1p <<<"$p")"); rm -rf -- "$1"; [ -z "$admin" ] || rm -rf -- "$admin"
    fi
  else
    rm -rf -- "$1"   # what a failed add left without an entry (the path was free before it)
  fi
  git -C "$HERE" branch -q -D "$2" >/dev/null 2>&1 || true   # the add makes it, refused or not; one already there was refused
}

# main_held_by_other <N> <worktree>: N's owner file exists and names another checkout than <worktree>.
main_held_by_other() {
  local owner
  owner=$(head -1 "$MAIN_STATE/i$1/owner" 2>/dev/null) || return 1
  [ -n "$owner" ] && [ "$(readlink -f "$owner" 2>/dev/null || echo "$owner")" != "$(readlink -f "$2")" ]
}

# --- discard <name> [--confirm] -------------------------------------------------------------------------------

# main_member_unpushed <git option>…: a member's commits on no remote: its HEAD, every branch and its stash, wherever they
# point (another branch, a detached HEAD). Never its tags: a release tag on no branch (jira-sdlc-plugin's lab tags) isn't
# the playground's work. 1 when it can't be read.
main_member_unpushed() {
  local s p revs=(HEAD --branches)
  s=$(git "$@" for-each-ref --format='%(refname)' refs/stash) || return 1
  [ -z "$s" ] || revs+=(refs/stash)
  p=$(git "$@" rev-list --count "${revs[@]}" --not --remotes) || return 1
  [[ $p =~ ^[0-9]+$ ]] || return 1
  echo "$p"
}

# main_lost <dir> <the root?>: "<uncommitted> <unpushed>" of a repo (the root's member pointers aren't its own work).
# The root's unpushed: its HEAD's (its git dir is the main checkout's, whose other branches aren't the playground's). A
# member's: main_member_unpushed's (its git dir is the playground's own and goes with it).
# 1 when either can't be read: a failed read is never "nothing to lose".
main_lost() {
  local s p
  if [ "$2" = 1 ]; then
    s=$(git -C "$1" status --porcelain --ignore-submodules=all) || return 1
    p=$(git -C "$1" rev-list --count HEAD --not --remotes) || return 1
  else
    s=$(git -C "$1" status --porcelain) || return 1
    p=$(main_member_unpushed -C "$1") || return 1
  fi
  [[ $p =~ ^[0-9]+$ ]] || return 1
  echo "$(grep -c . <<<"$s") $p"
}

# main_gone_lost <admin dir or empty> <branch>: what a playground whose folder was deleted would lose, one
# "<repo> <unpushed>" line per repo with commits on no remote (. the root). The root: its worktree's HEAD (in its admin
# dir) and <branch>. Each member: its git dir, modules/<name> in the admin dir (a nested submodule's under it), counted
# by main_member_unpushed (another branch, a detached HEAD, a stash); a submodule that isn't a member (a vendored one a
# stack checked out) is counted the same way, under its path. A git dir that matches no submodule's name in .gitmodules
# returns 1, as does any read that fails, its reason on stderr. A git
# dir still names its deleted folder as core.worktree, which git can't chdir into: the git dir itself stands in for it.
main_gone_lost() {
  local admin=$1 branch=$2 common revs=() d rel m name p found
  local -A sum=()
  common=$(git -C "$HERE" rev-parse --path-format=absolute --git-common-dir) || return 1
  d=${admin:-$common}
  [ -z "$admin" ] || revs+=(HEAD)
  p=$(git --git-dir="$common" for-each-ref --format='%(refname)' "refs/heads/$branch") || return 1
  [ -z "$p" ] || revs+=("refs/heads/$branch")
  if [ ${#revs[@]} -gt 0 ]; then
    p=$(git --git-dir="$d" --work-tree="$d" rev-list --count "${revs[@]}" --not --remotes) || return 1
    [[ $p =~ ^[0-9]+$ ]] || return 1
    [ "$p" = 0 ] || echo ". $p"
  fi
  [ -n "$admin" ] && [ -d "$admin/modules" ] || return 0
  found=$(find "$admin/modules" -type f -name HEAD) || { echo "can't list $admin/modules" >&2; return 1; }
  while IFS= read -r d; do
    [ -n "$d" ] || continue
    d=${d%/HEAD}; [ -d "$d/objects" ] || continue   # a git dir, not its logs/
    rel=${d#"$admin/modules/"} m=""
    for p in $(main_submodules); do
      name=$(main_member_name "$p")
      if [ "$rel" = "$name" ] || [[ $rel == "$name/modules/"* ]]; then m=$p; break; fi
    done
    [ -n "$m" ] || { echo "the git dir modules/$rel matches no submodule's name in .gitmodules" >&2; return 1; }
    p=$(main_member_unpushed --git-dir="$d" --work-tree="$d") || return 1
    [[ $p =~ ^[0-9]+$ ]] || return 1
    sum[$m]=$(( ${sum[$m]:-0} + p ))
  done <<<"$found"
  for m in "${!sum[@]}"; do [ "${sum[$m]}" = 0 ] || echo "$m ${sum[$m]}"; done
}

# main_admin_of <worktree path>: the main checkout's admin dir of that worktree (.git/worktrees/<id>, where its
# members' git dirs live under modules/), found by its gitdir file; nothing when git no longer has one.
# main_norm <path>: <path> with its folder's symlinks and .. resolved (cd -P), its last part as named; as given when its
# folder doesn't exist. Paths compare normalised: WORKTREES_DIR may be written with .. or through a symlink.
main_norm() {
  local d
  if d=$(cd -P -- "$(dirname -- "$1")" 2>/dev/null && pwd); then printf '%s/%s' "${d%/}" "$(basename -- "$1")"
  else printf '%s' "$1"; fi
}

# main_listed_at <path>: the worktree git lists at <path> (both normalised) as git names it, and on a second line
# "detached" when it's on no branch; nothing when git lists none there. 1 when git's list can't be read.
main_listed_at() {
  local want list line w="" det=""
  want=$(main_norm "$1")
  list=$(git -C "$HERE" worktree list --porcelain) || return 1
  while IFS= read -r line; do
    case $line in
      "worktree "*) [ -z "$w" ] || break; [ "$(main_norm "${line#worktree }")" != "$want" ] || w=${line#worktree } ;;
      detached) [ -z "$w" ] || det=detached ;;
    esac
  done <<<"$list"
  [ -z "$w" ] || printf '%s\n%s\n' "$w" "$det"
}

main_admin_of() {
  local common d
  common=$(git -C "$HERE" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || return 0
  for d in "$common"/worktrees/*/; do
    d=${d%/}
    [ "$(cat "$d/gitdir" 2>/dev/null)" = "$1/.git" ] && { printf '%s' "$d"; return 0; }
  done
  return 0
}

main_discard() {
  local name="" confirm="" wt gone="" admin="" n m dir u p rc any="" sep="" out branch expect
  while [ $# -gt 0 ]; do
    case $1 in
      --confirm) confirm=1; shift ;;
      -*) refuse "discard: unknown option $1 (./stack discard <name> [--confirm])" ;;
      *) [ -z "$name" ] || refuse "discard takes one name"; name=$1; shift ;;
    esac
  done
  pg_name "$name" discard
  branch="playground/$name"
  wt=$(git -C "$HERE" worktree list --porcelain | awk -v b="branch refs/heads/$branch" '/^worktree /{w=substr($0,10)} $0==b{print w; exit}')
  # Its folder deleted by hand: git still lists the worktree (its admin dir, with its members' git dirs, remains until
  # a prune). Discard finishes from here: the orphan torn down by this checkout's ./stack, that one admin dir removed.
  if [ -n "$wt" ] && [ ! -d "$wt" ]; then gone=$wt wt=""; admin=$(main_admin_of "$gone"); fi
  expect="$(main_worktrees_dir)/worktree-playground-$name"
  # The root left on a detached HEAD, its folder deleted: git lists it at its path, on no branch. Its own entry is
  # removed too (its HEAD's commits counted first); one on another branch is no longer only a playground (below).
  if [ -z "$wt$gone" ]; then
    p=$(main_listed_at "$expect") || refuse "can't read git's worktree list: nothing discarded"
    if [ "$(sed -n 2p <<<"$p")" = detached ] && [ ! -d "$(sed -n 1p <<<"$p")" ]; then
      gone=$(sed -n 1p <<<"$p"); admin=$(main_admin_of "$gone")
    fi
  fi
  [ -n "$wt" ] || [ ! -d "$expect" ] \
    || refuse "$expect is on $(git -C "$expect" branch --show-current 2>/dev/null || echo '?'), not $branch: no longer only a playground"
  for m in $(main_members); do
    [ -n "$wt" ] && [ -e "$wt/$m/.git" ] || continue
    [ "$(git -C "$wt/$m" branch --show-current)" = "$branch" ] \
      || refuse "$m in $wt is on $(git -C "$wt/$m" branch --show-current || echo '?'), not $branch: no longer only a playground"
  done
  n=$(main_instance_of "${wt:-${gone:-$expect}}")

  # What would be lost: per repo of the worktree; with its folder gone, the commits its git dirs still hold.
  out='{"would_lose": {'
  if [ -n "$wt" ]; then
    for m in . $(main_submodules); do
      dir="$wt/$m"; [ "$m" = . ] && dir=$wt
      [ "$m" = . ] || [ -e "$dir/.git" ] || continue
      u=$(main_lost "$dir" "$([ "$m" = . ] && echo 1 || echo 0)") || refuse "can't read what discarding $name would lose in $m: nothing discarded"
      read -r u p <<<"$u"
      [ "$u" = 0 ] && [ "$p" = 0 ] && continue
      any=1; out+="$sep$(js "$m"): {\"uncommitted\": $u, \"unpushed\": $p}"; sep=", "
      [ "$p" = 0 ] || log "would lose, in $m: $p commit(s) on no remote"
      [ "$u" = 0 ] || log "would lose, in $m: $u uncommitted path(s)"
    done
  else
    u=$(main_gone_lost "$admin" "$branch") || refuse "can't read what discarding $name would lose: nothing discarded"
    while read -r m p; do
      [ -n "$m" ] || continue
      any=1; out+="$sep$(js "$m"): {\"uncommitted\": 0, \"unpushed\": $p}"; sep=", "
      log "would lose, in $m: $p commit(s) on no remote"
    done <<<"$u"
  fi
  if [ -n "$any" ] && [ -z "$confirm" ]; then
    log "refused: discarding $name loses the work above; ./stack discard $name --confirm discards it anyway"
    printf '%s}}\n' "$out"; return 3
  fi

  if [ -n "$n" ]; then
    # The worktree's own ./stack (its code made the instance); with the worktree gone, the main checkout's tears the
    # orphan down. The owner file goes with the teardown; one an older stack left behind goes here.
    dir=${wt:-$HERE}
    mark "Stop instance $n"
    (cd "$dir" && ./stack stop --instance "$n") >&2 || { rc=$?; mark_failed "Stop instance $n" "$rc"; return 1; }
    mark "Tear down instance $n"
    (cd "$dir" && ./stack teardown --instance "$n") >&2 || { rc=$?; mark_failed "Tear down instance $n" "$rc"; return 1; }
    [ "$(head -1 "$MAIN_STATE/i$n/owner" 2>/dev/null)" != "$(readlink -f "${wt:-${gone:-$expect}}" 2>/dev/null || echo "${wt:-${gone:-$expect}}")" ] \
      || rm -f "$MAIN_STATE/i$n/owner"
  fi
  if [ -n "$wt" ]; then
    mark "Remove the worktree"
    git -C "$HERE" worktree remove --force "$wt" >&2 || { mark_failed "Remove the worktree" 1; return 1; }
  elif [ -n "$gone" ]; then
    # Only this worktree's entry: a plain `git worktree prune` would also drop other deleted worktrees' git dirs, and
    # the commits their members hold.
    mark "Remove the worktree"
    if [ -n "$admin" ]; then rm -rf -- "$admin" || { mark_failed "Remove the worktree" 1; return 1; }; fi
  fi
  mark "Delete the branches"
  for m in . $(main_members); do
    [ "$m" = . ] || main_checked_out "$m" || continue
    ! git -C "$HERE/$m" show-ref -q --verify "refs/heads/$branch" \
      || git -C "$HERE/$m" branch -q -D "$branch" >&2 || { mark_failed "Delete the branches" 1; return 1; }
  done
  printf '{"discarded": {"name": %s, "path": %s, "instance": %s}}\n' "$(js "$name")" \
    "$(if [ -n "$wt$gone" ]; then js "${wt:-$gone}"; else echo null; fi)" "${n:-null}"
}

# --- update ----------------------------------------------------------------------------------------------------

# Fetch, decide, then pull: a busy service stops it before anything moves. Exit 0 updated; 1 a step failed; 3 busy;
# 4 can't tell.
main_update() {
  local r dir branch before after files errs=0 said rc s
  local -a pull=() need=() moved=() restarted=()
  local -A from=() to=() changed=() skipped=()
  for r in . $(main_members); do
    dir="$HERE/$r"
    [ "$r" = . ] || main_checked_out "$r" || continue
    if [ -n "$(git -C "$dir" status --porcelain --untracked-files=no --ignore-submodules=all)" ]; then
      skipped[$r]="uncommitted changes"; log "  $r: skipped, uncommitted changes"; continue
    fi
    branch=$(git -C "$dir" branch --show-current)
    [ -n "$branch" ] || { skipped[$r]="detached HEAD"; log "  $r: skipped, detached HEAD"; continue; }
    git -C "$dir" rev-parse -q --verify '@{u}' >/dev/null 2>&1 \
      || { skipped[$r]="no upstream branch"; log "  $r ($branch): skipped, no upstream branch"; continue; }
    if ! git -C "$dir" fetch -q --no-recurse-submodules 2>/dev/null; then
      skipped[$r]="fetch failed"; errs=$((errs + 1)); log "  $r: fetch failed"; continue
    fi
    before=$(git -C "$dir" rev-parse HEAD) after=$(git -C "$dir" rev-parse '@{u}')
    [ "$before" != "$after" ] || { log "  $r ($branch): up to date"; continue; }
    git -C "$dir" merge-base --is-ancestor "$before" "$after" \
      || { skipped[$r]="diverged from its upstream"; log "  $r ($branch): skipped, diverged"; continue; }
    files=$(git -C "$dir" diff --name-only "$before" "$after")
    from[$r]=$before to[$r]=$after changed[$r]=$files; pull+=("$r")
    log "  $r ($branch): $(git -C "$dir" rev-list --count "$before..$after") new commit(s)"
    # shellcheck disable=SC2207
    need+=($(update_needs "$r" "$files"))
  done

  # Decide before anything moves: a restart the new code needs, of a service running work it would kill.
  for s in $SERVICES; do
    [[ " ${need[*]} " == *" $s "* ]] && update_running "$s" || continue
    rc=0; said=$(update_busy "$s") || rc=$?
    case $rc in
      0) ;;
      3) log "$s runs work a restart would kill: $said; nothing pulled"; printf '{"busy": {%s: %s}}\n' "$(js "$s")" "$(js "$said")"; return 3 ;;
      *) log "what $s runs can't be read: $said; nothing pulled"; printf '{"busy": {%s: null}}\n' "$(js "$s")"; return 4 ;;
    esac
  done

  for r in "${pull[@]}"; do
    mark "Pull $r"
    if git -C "$HERE/$r" -c submodule.recurse=false merge -q --ff-only "${to[$r]}" >&2; then moved+=("$r")
    else mark_failed "Pull $r" 1; errs=$((errs + 1)); fi
  done
  for r in "${moved[@]}"; do
    mark "Install $r"
    update_install "$r" "${changed[$r]}" >&2 || { mark_failed "Install $r" 1; errs=$((errs + 1)); }
  done
  mark "Migrate"
  if ! update_migrate >&2; then
    mark_failed "Migrate" 1; errs=$((errs + 1))
  else
    for s in $SERVICES; do
      [[ " ${need[*]} " == *" $s "* ]] && update_running "$s" || continue
      mark "Restart $s"
      if update_restart "$s" >&2; then restarted+=("$s"); else mark_failed "Restart $s" 1; errs=$((errs + 1)); fi
    done
  fi

  local sep="" o='{"updated": {"repos": {'
  for r in "${moved[@]}"; do o+="$sep$(js "$r"): {\"from\": $(js "${from[$r]:0:7}"), \"to\": $(js "${to[$r]:0:7}")}"; sep=", "; done
  o+='}, "skipped": {'; sep=""
  for r in "${!skipped[@]}"; do o+="$sep$(js "$r"): $(js "${skipped[$r]}")"; sep=", "; done
  o+='}, "restarted": ['; sep=""
  for s in "${restarted[@]}"; do o+="$sep$(js "$s")"; sep=", "; done
  printf '%s]}}\n' "$o"
  [ "$errs" = 0 ]
}

# main_verb <clone|discard|update> <args…>: the verb, in the main checkout only.
main_verb() {
  local verb=$1; shift
  main_only "$verb"
  MAIN_MEMBERS=$(members) || exit $?
  set +e
  case $verb in
    clone) main_clone "$@" ;;
    discard) main_discard "$@" ;;
    update) main_update "$@" ;;
  esac
}
