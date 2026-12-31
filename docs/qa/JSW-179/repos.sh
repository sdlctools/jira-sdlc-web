#!/usr/bin/env bash
# docs/qa/JSW-179.md's stand-in for the plugin's repos.sh, on an instance only (JSW_REPOS_SH): `next <KEY>` answers what the
# real one prints (contracts/repos-next.txt) for the scratch issues; every other verb is refused. It reads nothing.
[ "${1:-}" = next ] || { echo "error=the QA stand-in only answers next" ; exit 1; }
KEY=${2:-}; N=${KEY#CHK-}   # the workspace's pull request has the issue's number
state="approved merge user"; member=OPEN; root=OPEN; why="a jsw/review success covers every head: merge app#11, then land, then merge parent#$N last"
case "$KEY" in
  CHK-1) ;;
  CHK-2) state="merged - -"; member=MERGED; root=MERGED; why="every pull request has merged" ;;
  CHK-3) state="merging merge user"; member=MERGED; why="app#11 merged, their pointers on parent#$N: merge it last" ;;
  *) echo "error=no such issue in the QA project"; exit 1 ;;
esac
read -r st ac who <<< "$state"
printf 'key=%s\nkind=single\nstory=-\nbranch=feature/%s\nbase=development\nstate=%s\naction=%s\nwho=%s\ncode=-\nfrom=-\n' "$KEY" "$KEY" "$st" "$ac" "$who"
printf 'refresh=at-gates\nbehind=no\nblocked_by=-\nnotice=-\nreason=%s\n' "$why"
printf 'repo\tslug\tpr\tstate\tbase\thead\treview\tci\n'
printf '.\tqa/parent\t%s\t%s\tdevelopment\t%saaaaaaaaaaa\tsuccess\t%s\n' "$N" "$root" "$N" "$([ "$root" = OPEN ] && echo green || echo -)"
printf 'app\tqa/app\t11\t%s\tdevelopment\tbbbbbbbbbbbb\tsuccess\t%s\n' "$member" "$([ "$member" = OPEN ] && echo green || echo -)"
