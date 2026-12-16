#!/usr/bin/env bash
# release.sh: the release logic of the generic release workflows (JSW-141; the stack plugin's since JSW-143). One copy:
# the stack plugin ships it at skills/_shared/release/, with cut-release.yml, release.yml and release-all.yml beside
# it, and /stack:release copies them into a repo (.github/release/release.sh, .github/workflows/). The workflows only
# call it; everything that decides is here, so it is tested locally (the plugins repo's scripts/check-release.sh)
# instead of on a real release run.
# Docs: https://sdlctools.github.io/plugins/docs/step-by-step-installation/create-a-release-cycle
#
#   release.sh branches [<path>]                base=<branch> and production=<branch>, one per line: the `Branches: .`
#                                               line of <path>/stack.d/STACK.md (default `.`, this repo at the
#                                               checked-out ref; a member's checked-out folder). Each repo's own document
#                                               records its own branches, and only them (JSW-147). No document, no line,
#                                               or a malformed one: refused, saying what to write
#   release.sh latest-tag [<remote>]            the latest plain vX.Y.Z tag on <remote> (default origin), or nothing
#   release.sh next-version <prev tag> <bump>   X.Y.Z: <prev> (vX.Y.Z, or '' for none: 0.1.0) + patch|minor|major
#   release.sh parse-branch <head ref> [<prev>] next=vX.Y.Z and level=initial|major|minor|patch, one per line:
#                                               release/X.Y.Z (or the old release/sprint-X.Y.Z) names its version,
#                                               hotfix/* is a patch on <prev>; anything else fails
#   release.sh pin-members <X.Y.Z>              in a repo with submodules (a workspace): moves each member's gitlink
#                                               to the member's latest vX.Y.Z tag, which must contain the commit the
#                                               member is pinned at now, and commits; else changes nothing, names each
#                                               member to release first, exit 1. Prints `<path> <tag> <sha>` per member
#   release.sh member-versions                  `<path> <version>` per member gitlink at HEAD: the release tag on that
#                                               commit, or `untagged <sha>` (`unreadable <sha>` when its tags can't be
#                                               read). Nothing without submodules
#   release.sh member-states                    `<path> released|unreleased <latest tag or ->` per member gitlink at
#                                               HEAD: released when its latest vX.Y.Z tag contains the pinned commit
#   release.sh release-config                   bump=<patch|minor|major> and members=<paths>, from stack.d/STACK.md's
#                                               Release section (`Release bump:`, `Release members:`); unset: minor,
#                                               and every member gitlink at HEAD
#   release.sh release-members <bump> [<path>…] a workspace's release-all, each member named in turn (none: nothing):
#                                               a member whose pin is in its latest release is skipped; otherwise it is
#                                               cut here, as its own cut-release.yml would cut it (its latest tag plus
#                                               the bump, release/X.Y.Z pushed from its base, a PR into production with
#                                               cut-body's text; an open one is taken as it is; its branches are its own
#                                               stack.d/STACK.md's, read at the commit this one pins, before any member
#                                               is cut: a member with none there is refused), the PR marked ready and
#                                               merged with GH_TOKEN, which starts the member's own release.yml, and
#                                               its tag vX.Y.Z awaited, which must contain the pin. Prints `<path>
#                                               skipped|released <tag>` per member; the first failure stops it, exit 1,
#                                               naming it (a failed release.yml run by its URL)
#   release.sh cut-body <X.Y.Z> <branch> <yes|no> [<members file>]
#                                               the cut's draft PR body: the steps, each member's release (the file's
#                                               `<path> <tag> <sha>` lines), and, opened without RELEASE_MEMBERS_TOKEN
#                                               (no), that its checks don't run here: its content passed CI on the base
#   release.sh back-merge <vX.Y.Z>              merges origin/<production> into origin/<base> and pushes <base>, every
#                                               member gitlink kept at <base>'s (the release's pins never reach it);
#                                               a conflict elsewhere pushes sync/<production>-to-<base>-<vX.Y.Z> from
#                                               origin/<production> instead. Prints synced=pushed|up-to-date|conflict
#                                               (and sync_branch=<name> on a conflict)
#
# Every verb that names a branch reads it from stack.d/STACK.md (`branches`): no default, no environment variable.
# Environment: RELEASE_MEMBERS_TOKEN, a token that reads the members' repos when they are private (an https://github.com/ member URL
# is then read with it, and release-members pushes with it; never printed); release-members: GH_TOKEN (gh's: Contents
# and Pull requests write on the members, to open and merge their release PRs, and Actions read, to name a failed
# release), RELEASE_WAIT_S (how long the tag's wait may take, default 1800) and RELEASE_POLL_S (default 15).
# Exit 0 done, 1 refused (the reason on stderr), 2 usage.
set -euo pipefail

DOC=stack.d/STACK.md
SEMVER='^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$'

die() { echo "release.sh: $*" >&2; exit 1; }
# usage: the header's verbs and its Environment lines, up to the first line that isn't a comment
usage() { awk 'NR >= 9 && !/^#/ { exit } NR >= 9' "$0" >&2; exit 2; }

# --- the branches (JSW-147): stack.d/STACK.md's `Branches: . base=<b> production=<p>` line -------------------------
# One record per repo: each repo's own document records its own branches, and only them. A workspace reads a member's
# from the member's own document: locally its checked-out folder (`branches <path>`), in Release all at the commit it
# pins (member_branches).

# branches_in <document text> <where>: BR_BASE and BR_PROD, the text's `Branches: .` line. The line missing, repeated or
# malformed: return 1, BR_ERR naming <where> and what to write.
branches_in() {
  local where=$2 lines n line
  BR_BASE="" BR_PROD="" BR_ERR=""
  lines=$(printf '%s\n' "$1" | awk '$1 == "Branches:" && $2 == "."')
  n=$(printf '%s' "$lines" | grep -c . || true)
  if [ "$n" = 0 ]; then
    BR_ERR="$where records no branches: its Branches section needs the line \`Branches: . base=<branch> production=<branch>\` (/stack:survey or /stack:release writes it)"
    return 1
  fi
  [ "$n" = 1 ] || { BR_ERR="$where records its branches $n times: keep one \`Branches: . …\` line"; return 1; }
  line=$(printf '%s\n' "$lines" | sed 's/[[:space:]]*$//')
  if ! [[ $line =~ ^Branches:[[:space:]]+\.[[:space:]]+base=([^[:space:]]+)[[:space:]]+production=([^[:space:]]+)$ ]]; then
    BR_ERR="$where: '$line' isn't \`Branches: . base=<branch> production=<branch>\`"; return 1
  fi
  BR_BASE=${BASH_REMATCH[1]} BR_PROD=${BASH_REMATCH[2]}
  git check-ref-format --branch "$BR_BASE" >/dev/null 2>&1 || { BR_ERR="$where: '$BR_BASE' (the base) isn't a branch name"; return 1; }
  git check-ref-format --branch "$BR_PROD" >/dev/null 2>&1 || { BR_ERR="$where: '$BR_PROD' (production) isn't a branch name"; return 1; }
  [ "$BR_BASE" != "$BR_PROD" ] || { BR_ERR="$where: the base and production are both '$BR_BASE': they are two branches"; return 1; }
}

# branches_of [<dir>]: BR_BASE and BR_PROD from <dir>/stack.d/STACK.md (default `.`, the checked-out ref; a member's
# path, its checked-out folder), or dies saying what to write
branches_of() {
  local doc=$DOC
  [ "${1:-.}" = . ] || doc="${1%/}/$DOC"
  [ -f "$doc" ] || die "no $doc: it records the base and production branch (its Branches section, \`Branches: . base=<branch> production=<branch>\`); /stack:survey writes it, /stack:release checks it"
  branches_in "$(cat "$doc")" "$doc" || die "$BR_ERR"
}

# this_repo: BASE and PROD, this repo's branches
this_repo() { branches_of .; BASE=$BR_BASE PROD=$BR_PROD; }

# member_branches <name> <path> <pin>: BR_BASE and BR_PROD, the member's own stack.d/STACK.md at the commit this one pins
# (fetched by its sha from the member's remote: the pin is all there is to fetch). Dies naming the member when the
# commit can't be fetched, when it has submodules of its own (its cut would pin them: only its own Cut release does), or
# when its document records no branches there.
member_branches() {
  local name=$1 path=$2 pin=$3 url scratch text
  url=$(member_url "$name")
  scratch=$(mktemp -d)
  git init -q --bare "$scratch"
  mgit -C "$scratch" fetch -q --depth 1 --no-tags "$(murl "$url")" "$pin" 2>/dev/null \
    || mgit -C "$scratch" fetch -q --no-tags "$(murl "$url")" "$pin" 2>/dev/null \
    || { rm -rf "$scratch"; die "$path: can't fetch the commit it is pinned at (${pin:0:12}) from $url"; }
  if [ -n "$(git -C "$scratch" ls-tree "$pin" -- .gitmodules)" ]; then
    rm -rf "$scratch"; die "$path: it has submodules of its own: release it with its own Cut release"
  fi
  if ! text=$(git -C "$scratch" show "$pin:$DOC" 2>/dev/null); then
    rm -rf "$scratch"
    die "$path: no $DOC at the commit it is pinned at (${pin:0:12}): its own document records its branches (\`Branches: . base=<branch> production=<branch>\`), which Release all and its release.yml read: run /stack:release, or write it, in $path"
  fi
  rm -rf "$scratch"
  branches_in "$text" "$path's $DOC at ${pin:0:12}" || die "$BR_ERR"
}

# plain_latest: ls-remote lines on stdin → the highest plain vX.Y.Z tag name (prereleases such as vX.Y.Z-lab.N excluded)
plain_latest() { sed -E 's#^.*refs/tags/##; s#\^\{\}$##' | grep -E "$SEMVER" | sort -u | sort -V | tail -1 || true; }

latest_tag() {
  local out
  out=$(git ls-remote --refs --tags "${1:-origin}" 'v*') || die "can't read the tags of ${1:-origin}"
  printf '%s\n' "$out" | plain_latest
}

next_version() {
  local prev=$1 bump=$2 M m p
  case $bump in patch|minor|major) ;; *) die "the bump is patch, minor or major (got '$bump')" ;; esac
  [ -n "$prev" ] || { echo 0.1.0; return; }
  [[ $prev =~ $SEMVER ]] || die "'$prev' is not a vX.Y.Z tag"
  M=$((10#${BASH_REMATCH[1]})) m=$((10#${BASH_REMATCH[2]})) p=$((10#${BASH_REMATCH[3]}))
  case $bump in
    major) M=$((M + 1)) m=0 p=0 ;;
    minor) m=$((m + 1)) p=0 ;;
    patch) p=$((p + 1)) ;;
  esac
  echo "$M.$m.$p"
}

# above <a> <b>: a's X.Y.Z is higher than b's (both vX.Y.Z)
above() { [ "$1" != "$2" ] && [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | tail -1)" = "$1" ]; }

parse_branch() {
  local ref=$1 prev=${2:-} next level
  [ -z "$prev" ] || [[ $prev =~ $SEMVER ]] || die "'$prev' is not a vX.Y.Z tag"
  case $ref in
    release/*)
      [[ $ref =~ ^release/(sprint-)?((0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*))$ ]] \
        || die "release branch '$ref' is not release/X.Y.Z (no leading v): its name is the release's version; rename or re-cut the branch"
      next="v${BASH_REMATCH[2]}"
      if [ -z "$prev" ]; then level=initial
      else
        above "${next#v}" "${prev#v}" || die "$next is not above the latest release, $prev: rename or re-cut the branch"
        if [ "${next%%.*}" != "${prev%%.*}" ]; then level=major
        elif [ "$(echo "$next" | cut -d. -f2)" != "$(echo "$prev" | cut -d. -f2)" ]; then level=minor
        else level=patch; fi
      fi ;;
    hotfix/*)
      [ -n "$prev" ] || die "a hotfix can't come before the first release (no vX.Y.Z tag yet)"
      next="v$(next_version "$prev" patch)" level=patch ;;
    *) die "'$ref' is neither release/* nor hotfix/*" ;;
  esac
  printf 'next=%s\nlevel=%s\n' "$next" "$level"
}

# --- members (a workspace's submodules) ---------------------------------------------------------------------------

# members: `<name> <path>` per submodule .gitmodules declares
members() {
  [ -f .gitmodules ] || return 0
  git config -f .gitmodules --get-regexp '^submodule\..*\.path$' | sed -E 's/^submodule\.(.*)\.path (.*)$/\1 \2/' || true
}

# member_url <name>: its URL, a relative one resolved against origin's as git does (each ../ drops one component)
member_url() {
  local u base
  u=$(git config -f .gitmodules "submodule.$1.url") || die "submodule $1 has no url in .gitmodules"
  case $u in
    ./*|../*)
      base=$(git remote get-url origin) || die "no origin to resolve $1's relative url against"
      base=${base%/}
      while :; do
        case $u in
          ../*) base=${base%/*} u=${u#../} ;;
          ./*) u=${u#./} ;;
          *) break ;;
        esac
      done
      u="$base/$u" ;;
  esac
  echo "$u"
}

# murl <url>: the URL to read a member at: with RELEASE_MEMBERS_TOKEN for a github.com one. Never printed.
murl() {
  if [ -n "${RELEASE_MEMBERS_TOKEN:-}" ] && [[ $1 == https://github.com/* ]]; then
    echo "https://x-access-token:${RELEASE_MEMBERS_TOKEN}@${1#https://}"
  else echo "$1"; fi
}
# mgit <git args…>: git for a member's URL: with a token, the checkout's own github.com header cleared, so the
# token is the credential sent.
mgit() {
  if [ -n "${RELEASE_MEMBERS_TOKEN:-}" ]; then git -c 'http.https://github.com/.extraheader=' "$@"; else git "$@"; fi
}

# gitlink <path>: the commit HEAD pins <path> at, or nothing when HEAD has no gitlink there
gitlink() { git ls-tree HEAD -- "$1" | awk '$2 == "commit" { print $3 }'; }

# peeled <tag> <ls-remote lines>: the commit <tag> names
peeled() {
  local c
  c=$(printf '%s\n' "$2" | awk -v r="refs/tags/$1^{}" '$2 == r { print $1 }')
  [ -n "$c" ] || c=$(printf '%s\n' "$2" | awk -v r="refs/tags/$1" '$2 == r { print $1 }')
  echo "$c"
}

# member_state <name> <path> <pin>: STATE (released: the member's latest vX.Y.Z tag contains <pin>; unreleased: it
# doesn't; untagged: no release yet), TAG and TAGC (that tag and its commit, empty when untagged). Dies when the
# member's tags or the tag's history can't be read: never a guess.
member_state() {
  local name=$1 path=$2 pin=$3 url refs scratch rc
  url=$(member_url "$name")
  refs=$(mgit ls-remote --tags "$(murl "$url")") || die "$path: can't read its tags from $url (private? set RELEASE_MEMBERS_TOKEN)"
  TAG=$(printf '%s\n' "$refs" | plain_latest) TAGC=""
  if [ -z "$TAG" ]; then STATE=untagged; return 0; fi
  TAGC=$(peeled "$TAG" "$refs")
  if [ "$TAGC" = "$pin" ]; then STATE=released; return 0; fi
  # Does the tag contain the pin? Fetch the tag's history (no blobs) into a scratch repo: the pin is in it, or not.
  scratch=$(mktemp -d)
  git init -q --bare "$scratch"
  mgit -C "$scratch" fetch -q --filter=blob:none --no-tags "$(murl "$url")" "refs/tags/$TAG:refs/tags/$TAG" 2>/dev/null \
    || mgit -C "$scratch" fetch -q --no-tags "$(murl "$url")" "refs/tags/$TAG:refs/tags/$TAG" \
    || { rm -rf "$scratch"; die "$path: can't fetch $TAG from $url"; }
  rc=0
  if git -C "$scratch" cat-file -e "$pin^{commit}" 2>/dev/null; then
    git -C "$scratch" merge-base --is-ancestor "$pin" "$TAGC" || rc=$?
  else rc=1; fi
  rm -rf "$scratch"
  case $rc in
    0) STATE=released ;;
    1) STATE=unreleased ;;
    *) die "$path: can't tell whether $TAG contains ${pin:0:12}" ;;
  esac
}

pin_members() {
  local version=$1 name path pin fails="" plan=""
  [[ "v$version" =~ $SEMVER ]] || die "'$version' is not X.Y.Z"
  while read -r name path; do
    [ -n "$name" ] || continue
    pin=$(gitlink "$path")
    [ -n "$pin" ] || continue   # declared, not recorded: nothing to pin
    member_state "$name" "$path" "$pin"
    case $STATE in
      untagged) fails+="$path: no release yet (no vX.Y.Z tag): release it first"$'\n'; continue ;;
      unreleased) fails+="$path: its latest release, $TAG, doesn't contain the commit it is pinned at (${pin:0:12}): release it first"$'\n'; continue ;;
    esac
    plan+="$path $TAG $TAGC"$'\n'
  done < <(members)
  if [ -n "$fails" ]; then
    printf '%s' "$fails" | sed 's/^/release.sh: /' >&2
    exit 1
  fi
  [ -n "$plan" ] || return 0
  while read -r path TAG TAGC; do
    [ -n "$path" ] || continue
    git update-index --cacheinfo "160000,$TAGC,$path"
    echo "$path $TAG $TAGC"
  done <<<"$plan"
  if ! git diff --cached --quiet; then
    git commit -q -m "release $version: pin each member at its release" \
      -m "$(printf '%s' "$plan" | awk 'NF { print "- " $1 " " $2 }')"
  fi
}

member_states() {
  local name path pin
  while read -r name path; do
    [ -n "$name" ] || continue
    pin=$(gitlink "$path")
    [ -n "$pin" ] || continue
    member_state "$name" "$path" "$pin"
    case $STATE in released) echo "$path released $TAG" ;; *) echo "$path unreleased ${TAG:--}" ;; esac
  done < <(members)
}

# --- a workspace's release-all (JSW-143) ---------------------------------------------------------------------------

# release_config: the Release section's two lines of stack.d/STACK.md (written by /stack:release), else the defaults.
release_config() {
  local doc=stack.d/STACK.md bump="" list="" p known
  if [ -f "$doc" ]; then
    bump=$(sed -n 's/^Release bump: *\([a-z]*\) *$/\1/p' "$doc" | head -1)
    list=$(sed -n 's/^Release members: *\(.*\)$/\1/p' "$doc" | head -1 | sed 's/ *$//')
  fi
  bump=${bump:-minor}
  case $bump in patch|minor|major) ;; *) die "$doc: 'Release bump: $bump' isn't patch, minor or major" ;; esac
  # an if, not `[ … ] && echo`: a declared submodule the commit doesn't pin, read last, must not end the loop on a 1
  # (set -e and pipefail would end the script, silently: run 783's note)
  known=$(members | while read -r _ p; do if [ -n "$(gitlink "$p")" ]; then echo "$p"; fi; done)
  if [ -z "$list" ]; then list=$(printf '%s\n' "$known" | paste -sd' ' -)
  elif [ "$list" = none ]; then list=""
  else
    for p in $list; do
      printf '%s\n' "$known" | grep -qxF -- "$p" || die "$doc: 'Release members:' names $p, which isn't a member this commit pins"
    done
  fi
  printf 'bump=%s\nmembers=%s\n' "$bump" "$list"
}

# slug_of <url>: owner/repo of a member's URL (https://github.com/o/r(.git), git@github.com:o/r(.git), or any path's
# last two components)
slug_of() {
  local u=${1%/} rest
  u=${u%.git}; rest=${u%/*}
  echo "${rest##*[/:]}/${u##*/}"
}

# wait_for <what> <command…>: runs the command every RELEASE_POLL_S until it succeeds with output, which is printed;
# exit 3 from it is a failure it found (its output says what): dies at once; RELEASE_WAIT_S without → dies.
wait_for() {
  local what=$1 waited=0 out rc; shift
  while :; do
    rc=0; out=$("$@" 2>/dev/null) || rc=$?
    if [ "$rc" = 0 ] && [ -n "$out" ]; then printf '%s\n' "$out"; return 0; fi
    [ "$rc" != 3 ] || die "$what: $out"
    [ "$waited" -lt "$WAIT_S" ] || die "$what: nothing after ${WAIT_S}s"
    sleep "$POLL_S"; waited=$((waited + POLL_S))
  done
}

# cut_member <name> <path> <url> <slug> <next> <base>: release/<next> on the member's origin, from its base (pushed with
# RELEASE_MEMBERS_TOKEN when its URL is GitHub's), as its own cut-release.yml cuts it. A member with submodules of its
# own is refused: its cut would pin them, which only its own Cut release does.
cut_member() {
  local name=$1 path=$2 url=$3 slug=$4 next=$5 base=$6 scratch tip
  scratch=$(mktemp -d)
  git init -q --bare "$scratch"
  # The tip alone: the push needs no history, the member's origin has it.
  mgit -C "$scratch" fetch -q --depth 1 --no-tags "$(murl "$url")" "+refs/heads/$base:refs/heads/$base" 2>/dev/null \
    || mgit -C "$scratch" fetch -q --no-tags "$(murl "$url")" "+refs/heads/$base:refs/heads/$base" \
    || { rm -rf "$scratch"; die "$path: can't fetch $base from $slug (its base, as its own $DOC records it)"; }
  tip=$(git -C "$scratch" rev-parse "refs/heads/$base")
  if [ -n "$(git -C "$scratch" ls-tree "$tip" -- .gitmodules)" ]; then
    rm -rf "$scratch"; die "$path: it has submodules of its own: release it with its own Cut release"
  fi
  mgit -C "$scratch" push -q "$(murl "$url")" "$tip:refs/heads/release/$next" 2>/dev/null \
    || { rm -rf "$scratch"; die "$path: can't push release/$next to $slug (the token needs Contents: write there)"; }
  rm -rf "$scratch"
}

release_members() {
  # BASE and PROD local: each member's own, which cut_body reads
  local bump=$1 want name path pin url slug next branch since pr found body BASE PROD i n=0; shift
  local -a M_NAME M_PATH M_PIN M_STATE M_TAG M_BASE M_PROD
  case $bump in patch|minor|major) ;; *) die "the bump is patch, minor or major (got '$bump')" ;; esac
  WAIT_S=${RELEASE_WAIT_S:-1800} POLL_S=${RELEASE_POLL_S:-15}
  # Read first, touch nothing: each member's state, and each unreleased one's branches from its own document at its
  # pin. A member that isn't one, or whose document records no branches, stops it before any member is cut.
  for want in "$@"; do
    found=""
    while read -r name path; do [ "$path" = "$want" ] && { found=$name; break; }; done < <(members)
    [ -n "$found" ] || die "$want isn't a member (.gitmodules)"
    name=$found path=$want
    pin=$(gitlink "$path")
    [ -n "$pin" ] || die "$path: this commit pins no commit there"
    member_state "$name" "$path" "$pin"
    BR_BASE="" BR_PROD=""
    [ "$STATE" = released ] || member_branches "$name" "$path" "$pin"
    M_NAME[n]=$name M_PATH[n]=$path M_PIN[n]=$pin M_STATE[n]=$STATE M_TAG[n]=$TAG M_BASE[n]=$BR_BASE M_PROD[n]=$BR_PROD
    n=$((n + 1))
  done
  for ((i = 0; i < n; i++)); do
    name=${M_NAME[i]} path=${M_PATH[i]} pin=${M_PIN[i]} TAG=${M_TAG[i]} BASE=${M_BASE[i]} PROD=${M_PROD[i]}
    if [ "${M_STATE[i]}" = released ]; then echo "$path skipped $TAG"; continue; fi
    [ -n "${GH_TOKEN:-}" ] || die "$path: its pin (${pin:0:12}) isn't in a release, and releasing it needs a token that may push to it and merge its PR (the RELEASE_MEMBERS_TOKEN secret)"
    url=$(member_url "$name"); slug=$(slug_of "$url")
    next=$(next_version "$TAG" "$bump"); branch="release/$next"
    # Its cut, here: one already open (a rerun after a stop) is taken as it is; else its branch and its PR.
    pr=$(gh pr list -R "$slug" --head "$branch" --base "$PROD" --state open --json number --jq '.[0].number // empty') \
      || die "$path: can't read $slug's pull requests"
    if [ -z "$pr" ]; then
      cut_member "$name" "$path" "$url" "$slug" "$next" "$BASE"
      body=$(mktemp)
      cut_body "$next" "$branch" yes > "$body"
      pr=$(gh pr create -R "$slug" --base "$PROD" --head "$branch" --draft --title "Release v$next" --body-file "$body") \
        || { rm -f "$body"; die "$path: can't open $slug's release PR from $branch (the token needs Pull requests: write there)"; }
      rm -f "$body"
      pr=${pr##*/}
    fi
    gh pr ready "$pr" -R "$slug" >/dev/null 2>&1 || true   # a draft; one marked ready already is fine
    since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    gh pr merge "$pr" -R "$slug" --merge >/dev/null || die "$path: can't merge $slug#$pr (its checks, or a protected $PROD?)"
    wait_for "$path: $slug's release.yml tagging v$next" release_tag "$url" "$slug" "v$next" "$since" >/dev/null || exit 1
    member_state "$name" "$path" "$pin"
    [ "$STATE" = released ] && [ "$TAG" = "v$next" ] \
      || die "$path: v$next was tagged, but its latest release ($TAG) doesn't contain the pin ${pin:0:12} (is the pin on $BASE?)"
    echo "$path released v$next"
  done
}

# release_tag <url> <slug> <tag> <since>: the tag, once the member's release.yml pushed it; a release.yml run started
# since <since> that failed: its URL, exit 3 (gh run list: the token's Actions read). Nothing yet: exit 1.
release_tag() {
  local out failed
  out=$(mgit ls-remote --tags "$(murl "$1")" "refs/tags/$3") || return 1
  if [ -n "$out" ]; then echo "$3"; return 0; fi
  failed=$(gh run list -R "$2" --workflow release.yml --limit 5 --json status,conclusion,createdAt,url \
    --jq "[.[] | select(.createdAt >= \"$4\" and .status == \"completed\" and .conclusion != \"success\" and .conclusion != \"skipped\")][0].url // empty") || return 1
  [ -z "$failed" ] || { echo "its release.yml failed: $failed"; return 3; }
  return 1
}

# cut_body <X.Y.Z> <branch> <yes|no> [<members file>]: the text, for the repo whose branches BASE and PROD are
cut_body() {
  local next=$1 branch=$2 token=$3 file=${4:-}
  echo "Release cut from ${BASE}."
  echo
  echo "1. QA runs on this branch. Fixes are PRs into ${branch}; no new features go in."
  echo "2. When it is green, mark this draft PR ready and merge it into ${PROD}."
  echo "3. release.yml then tags v${next}, publishes the GitHub Release, merges ${PROD}"
  echo "   back into ${BASE} and deletes this branch."
  echo
  echo "The version is the branch name's. To ship another one, rename or re-cut the branch."
  if [ -n "$file" ] && [ -s "$file" ]; then
    echo
    echo "Members, each pinned at its release:"
    echo
    awk 'NF { print "- " $1 " " $2 }' "$file"
  fi
  if [ "$token" != yes ]; then
    echo
    echo "Opened with the built-in token, whose pushes start no workflows: this PR's checks don't run. Its content"
    echo "passed CI on ${BASE}; set a RELEASE_MEMBERS_TOKEN secret for the release PR's own checks."
  fi
}

member_versions() {
  local name path pin url refs tag
  while read -r name path; do
    [ -n "$name" ] || continue
    pin=$(gitlink "$path")
    [ -n "$pin" ] || continue
    url=$(member_url "$name")
    if ! refs=$(mgit ls-remote --tags "$(murl "$url")" 2>/dev/null); then
      echo "$path unreadable $pin"; continue
    fi
    tag=$(printf '%s\n' "$refs" | awk -v c="$pin" '$1 == c { print $2 }' | plain_latest)
    if [ -n "$tag" ]; then echo "$path $tag"; else echo "$path untagged $pin"; fi
  done < <(members)
}

back_merge() {
  local next=$1 wt rc=0 links other path sha branch
  this_repo
  git fetch -q origin "+refs/heads/$BASE:refs/remotes/origin/$BASE" "+refs/heads/$PROD:refs/remotes/origin/$PROD" \
    || die "can't fetch $BASE and $PROD"
  if git merge-base --is-ancestor "origin/$PROD" "origin/$BASE"; then
    echo "synced=up-to-date"; return 0
  fi
  # A worktree of its own: the caller's checkout (and the hooks in it) stays where it is.
  wt=$(mktemp -d)
  git worktree add -q --detach "$wt" "origin/$BASE"
  # shellcheck disable=SC2064
  trap "git worktree remove --force '$wt' >/dev/null 2>&1 || true; rm -rf '$wt'" EXIT
  git -C "$wt" merge -q --no-ff --no-commit "origin/$PROD" >/dev/null 2>&1 || rc=$?
  # Every gitlink back at the base's: a release pins members at their tags on the production branch only.
  links=$(git -C "$wt" ls-tree -r HEAD | awk '$2 == "commit" { print $3 " " $4 }')
  while read -r sha path; do
    [ -n "$path" ] || continue
    printf '0 0000000000000000000000000000000000000000\t%s\n160000 %s 0\t%s\n' "$path" "$sha" "$path" \
      | git -C "$wt" update-index --index-info
  done <<<"$links"
  other=$(git -C "$wt" ls-files -u | cut -f2 | sort -u)
  if [ -n "$other" ]; then
    git -C "$wt" merge --abort
    branch="sync/$PROD-to-$BASE-$next"
    git push -q origin "+refs/remotes/origin/$PROD:refs/heads/$branch" || die "can't push $branch"
    printf 'synced=conflict\nsync_branch=%s\n' "$branch"
    echo "release.sh: merging $PROD into $BASE conflicts on: $(echo "$other" | tr '\n' ' ')" >&2
    return 0
  fi
  [ "$rc" = 0 ] || [ -f "$(git -C "$wt" rev-parse --git-path MERGE_HEAD)" ] || die "the merge of $PROD into $BASE failed"
  git -C "$wt" commit -q --no-edit -m "chore: sync $PROD into $BASE after $next"
  git -C "$wt" push -q origin "HEAD:refs/heads/$BASE" || die "can't push $BASE (did it move? rerun)"
  echo "synced=pushed"
}

[ $# -ge 1 ] || usage
cmd=$1; shift
case $cmd in
  branches) [ $# -le 1 ] || usage; branches_of "${1:-.}"; printf 'base=%s\nproduction=%s\n' "$BR_BASE" "$BR_PROD" ;;
  latest-tag) [ $# -le 1 ] || usage; latest_tag "$@" ;;
  next-version) [ $# -eq 2 ] || usage; next_version "$@" ;;
  parse-branch) [ $# -ge 1 ] && [ $# -le 2 ] || usage; parse_branch "$@" ;;
  pin-members) [ $# -eq 1 ] || usage; pin_members "$1" ;;
  member-versions) [ $# -eq 0 ] || usage; member_versions ;;
  member-states) [ $# -eq 0 ] || usage; member_states ;;
  release-config) [ $# -eq 0 ] || usage; release_config ;;
  release-members) [ $# -ge 1 ] || usage; release_members "$@" ;;
  cut-body) [ $# -ge 3 ] && [ $# -le 4 ] || usage; this_repo; cut_body "$@" ;;
  back-merge) [ $# -eq 1 ] || usage; back_merge "$1" ;;
  *) usage ;;
esac
