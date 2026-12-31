#!/usr/bin/env bash
# docs/qa/JSW-179.md's stand-in for the plugin's gh.sh, on an instance only (JSW_GH_SH): what GitHub answers about the
# scratch pull requests (contracts/gh.txt): one green check on every head. It asks nobody.
case "$*" in
  "api repos/"*"/actions/runs?head_sha="*)
    sha=${2#*head_sha=}; sha=${sha%%&*}
    printf '{"total_count":1,"workflow_runs":[{"id":7,"workflow_id":7,"name":"CI","path":".github/workflows/ci.yml","event":"pull_request","head_sha":"%s","run_number":1,"run_attempt":1,"status":"completed","conclusion":"success"}]}\n' "$sha" ;;
  "api repos/"*"/actions/runs/7/jobs"*) echo '{"jobs":[{"name":"build","status":"completed","conclusion":"success"}]}' ;;
  "api repos/qa/app/pulls/15 "*) printf '%s\t%s\tgrace\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" ffffffffffffffffffffffffffffffffffffffff ;;   # merged by hand, on another commit
  "api repos/qa/app/pulls/14 "*) printf '\tbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\t\n' ;;   # not merged
  "api repos/"*"/pulls/"*) printf '%s\tbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\tqa-bot\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" ;;
  "api repos/"*"/branches/"*) echo 1111111111111111111111111111111111111111 ;;
  "api repos/"*"/commits/"*) printf '%s0000000000000000000000000000\n' "${2##*/}" ;;
  "pr view "*) echo '{"files":[{"path":"README.md"}],"additions":3,"deletions":1,"changedFiles":1,"mergeable":"MERGEABLE","mergeStateStatus":"CLEAN","headRefOid":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}' ;;
  *) echo "gh: the QA stand-in has no answer for this" >&2; exit 1 ;;
esac
