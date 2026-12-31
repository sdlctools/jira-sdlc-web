#!/usr/bin/env bash
# docs/qa/JSW-178.md's stand-in for the plugin's repos.sh, on an instance only (JSW_REPOS_SH): `next <KEY>` answers what the
# real one prints (contracts/repos-next.txt) for the scratch issues; every other verb is refused. It reads nothing.
[ "${1:-}" = next ] || { echo "error=the QA stand-in only answers next" ; exit 1; }
KEY=${2:-}; N=${KEY#CHK-}   # the workspace's pull request has the issue's number
A=aaaaaaaaaaaa; M=bbbbbbbbbbbb
state="approved merge user"; root=after-land; member=green; mstate=OPEN; checks=""
why="a jsw/review success covers every head: merge app#11, then land, then merge parent#$N last"
later="contracts.yml on parent#$N is judged once the members' commits are on it"
case "$KEY" in
  CHK-1) checks="after-land contracts.yml"; why="$why; $later" ;;
  CHK-2) checks="after-land contracts.yml"; why="$why; $later" ;;
  CHK-3) root=green; why="$why" ;;
  CHK-4) state="merging merge user"; mstate=MERGED; member=-; root=pending; checks="unstarted contracts.yml"
         why="app#11 merged, their pointers on parent#$N: merge it last; CI pending on parent#$N (contracts.yml not started): merge once it's green" ;;
  CHK-5) root=pending; checks="untold contracts.yml"; why="$why; CI pending on parent#$N (contracts.yml: GitHub can't tell yet): merge once it's green" ;;
  *) echo "error=no such issue in the QA project"; exit 1 ;;
esac
read -r st ac who <<< "$state"
printf 'key=%s\nkind=single\nstory=-\nbranch=feature/%s\nbase=development\nstate=%s\naction=%s\nwho=%s\ncode=-\nfrom=-\n' "$KEY" "$KEY" "$st" "$ac" "$who"
printf 'refresh=at-gates\nbehind=no\nblocked_by=-\nnotice=-\nreason=%s\n' "$why"
[ -z "$checks" ] || printf 'checks=qa/parent#%s %s\n' "$N" "$checks"
printf 'repo\tslug\tpr\tstate\tbase\thead\treview\tci\n'
printf '.\tqa/parent\t%s\tOPEN\tdevelopment\t%s\tsuccess\t%s\n' "$N" "$(printf '%s%s' "$N" "$A" | cut -c1-12)" "$root"
printf 'app\tqa/app\t11\t%s\tdevelopment\t%s\tsuccess\t%s\n' "$mstate" "$M" "$member"
