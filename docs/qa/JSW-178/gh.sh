#!/usr/bin/env bash
# docs/qa/JSW-178.md's stand-in for the plugin's gh.sh, on an instance only (JSW_GH_SH): what GitHub answers about the
# scratch pull requests (contracts/gh.txt). The workspace's head is <issue number>aaa…, so each issue has its own answers.
OTHER='{"id":900,"name":"Contracts","path":".github/workflows/contracts.yml","event":"pull_request","head_sha":"cccccccccccccccccccccccccccccccccccccccc","run_number":300,"run_attempt":1,"status":"completed","conclusion":"failure"}'
sha() { printf '%s%s' "$1" aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa | cut -c1-40; }
run() {   # run <id> <name> <file> <sha> <status> <conclusion>
  printf '{"id":%s,"workflow_id":%s,"name":"%s","path":".github/workflows/%s","event":"pull_request","head_sha":"%s","run_number":%s,"run_attempt":1,"status":"%s","conclusion":%s,"html_url":"https://github.com/qa/parent/actions/runs/%s"}' \
    "$1" "$1" "$2" "$3" "$4" "$1" "$5" "$6" "$1"; }
runs() { printf '{"total_count":%s,"workflow_runs":[%s]}\n' "$1" "$2"; }
view() { printf '{"files":[{"path":"README.md","additions":3,"deletions":1}],"additions":3,"deletions":1,"changedFiles":1,"mergeable":"MERGEABLE","mergeStateStatus":"CLEAN","headRefOid":"%s"}\n' "$1"; }
case "$*" in   # the workspace's pull request has its issue's number, the member's is 11
  "pr view 11 -R qa/app "*) view bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb; exit 0 ;;
  "pr view "[1-5]" -R qa/parent "*) view "$(sha "$3")"; exit 0 ;;
esac
case "${2:-}" in
  *qa/app/actions/runs\?head_sha=*) runs 1 "$(run 21 CI ci.yml bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb completed '"success"')" ;;
  *qa/parent/actions/runs\?head_sha=1a*) runs 1 "$(run 31 Contracts contracts.yml "$(sha 1)" completed '"failure"')" ;;
  *qa/parent/actions/runs\?head_sha=2a*) runs 2 "$(run 32 Contracts contracts.yml "$(sha 2)" completed '"failure"'),$(run 33 Nightly nightly.yml "$(sha 2)" completed '"failure"')" ;;
  *qa/parent/actions/runs\?head_sha=3a*) runs 2 "" ;;
  *qa/parent/actions/runs\?head_sha=4a*) runs 0 "" ;;
  *qa/parent/actions/runs\?head_sha=5a*) runs 1 "" ;;
  *qa/parent/actions/runs\?per_page=100) runs 900 "$(run 34 Contracts contracts.yml "$(sha 3)" completed '"success"'),$(run 35 Release release.yml "$(sha 3)" completed '"success"'),$OTHER" ;;
  */actions/runs/*/jobs*) echo '{"jobs":[]}' ;;
  *) echo "gh: the QA stand-in has no answer for: $*" >&2; exit 1 ;;
esac
