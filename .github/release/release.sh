#!/usr/bin/env bash
# release.sh: the release logic of jira-sdlc's generic release workflows (JSW-141). One copy: the plugin ships it at
# skills/_shared/release/, with cut-release.yml and release.yml beside it, and jst-install copies the three into a repo
# (.github/release/release.sh, .github/workflows/). The workflows only call it; everything that decides is here, so it
# is tested locally (the plugin's scripts/check-release.sh) instead of on a real release run.
# Docs: https://sdlctools.github.io/plugins/docs/step-by-step-installation/create-a-release-cycle
#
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
#   release.sh back-merge <vX.Y.Z>              merges origin/<production> into origin/<base> and pushes <base>, every
#                                               member gitlink kept at <base>'s (the release's pins never reach it);
#                                               a conflict elsewhere pushes sync/<production>-to-<base>-<vX.Y.Z> from
#                                               origin/<production> instead. Prints synced=pushed|up-to-date|conflict
#                                               (and sync_branch=<name> on a conflict)
#
# Environment: RELEASE_BASE_BRANCH (default development), RELEASE_PRODUCTION_BRANCH (default main);
# RELEASE_MEMBERS_TOKEN, a token that reads the members' repos when they are private (an https://github.com/ member URL
# is then read with it; never printed). Exit 0 done, 1 refused (the reason on stderr), 2 usage.
set -euo pipefail

BASE=${RELEASE_BASE_BRANCH:-development}
PROD=${RELEASE_PRODUCTION_BRANCH:-main}
SEMVER='^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$'

die() { echo "release.sh: $*" >&2; exit 1; }
usage() { sed -n '8,24p' "$0" >&2; exit 2; }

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

pin_members() {
  local version=$1 name path pin url refs tag tagc scratch rc fails="" plan="" line
  [[ "v$version" =~ $SEMVER ]] || die "'$version' is not X.Y.Z"
  while read -r name path; do
    [ -n "$name" ] || continue
    pin=$(gitlink "$path")
    [ -n "$pin" ] || continue   # declared, not recorded: nothing to pin
    url=$(member_url "$name")
    refs=$(mgit ls-remote --tags "$(murl "$url")") || die "$path: can't read its tags from $url (private? set RELEASE_MEMBERS_TOKEN)"
    tag=$(printf '%s\n' "$refs" | plain_latest)
    if [ -z "$tag" ]; then
      fails+="$path: no release yet (no vX.Y.Z tag): release it first"$'\n'; continue
    fi
    tagc=$(peeled "$tag" "$refs")
    if [ "$tagc" != "$pin" ]; then
      # Does the tag contain the pin? Fetch the tag's history (no blobs) into a scratch repo: the pin is in it, or not.
      scratch=$(mktemp -d)
      git init -q --bare "$scratch"
      mgit -C "$scratch" fetch -q --filter=blob:none --no-tags "$(murl "$url")" "refs/tags/$tag:refs/tags/$tag" 2>/dev/null \
        || mgit -C "$scratch" fetch -q --no-tags "$(murl "$url")" "refs/tags/$tag:refs/tags/$tag" \
        || { rm -rf "$scratch"; die "$path: can't fetch $tag from $url"; }
      rc=0
      if git -C "$scratch" cat-file -e "$pin^{commit}" 2>/dev/null; then
        git -C "$scratch" merge-base --is-ancestor "$pin" "$tagc" || rc=$?
      else rc=1; fi
      rm -rf "$scratch"
      case $rc in
        0) ;;
        1) fails+="$path: its latest release, $tag, doesn't contain the commit it is pinned at (${pin:0:12}): release it first"$'\n'; continue ;;
        *) die "$path: can't tell whether $tag contains ${pin:0:12}" ;;
      esac
    fi
    plan+="$path $tag $tagc"$'\n'
  done < <(members)
  if [ -n "$fails" ]; then
    printf '%s' "$fails" | sed 's/^/release.sh: /' >&2
    exit 1
  fi
  [ -n "$plan" ] || return 0
  while read -r path tag tagc; do
    [ -n "$path" ] || continue
    git update-index --cacheinfo "160000,$tagc,$path"
    echo "$path $tag $tagc"
  done <<<"$plan"
  if ! git diff --cached --quiet; then
    git commit -q -m "release $version: pin each member at its release" \
      -m "$(printf '%s' "$plan" | awk 'NF { print "- " $1 " " $2 }')"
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
  latest-tag) [ $# -le 1 ] || usage; latest_tag "$@" ;;
  next-version) [ $# -eq 2 ] || usage; next_version "$@" ;;
  parse-branch) [ $# -ge 1 ] && [ $# -le 2 ] || usage; parse_branch "$@" ;;
  pin-members) [ $# -eq 1 ] || usage; pin_members "$1" ;;
  member-versions) [ $# -eq 0 ] || usage; member_versions ;;
  back-merge) [ $# -eq 1 ] || usage; back_merge "$1" ;;
  *) usage ;;
esac
