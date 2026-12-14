# Onboarding, slices 2–6: survey, stack, runs, instances (design)

Status: slices 2–3 built 2026-11-24 in the plugin (`feature/onboarding-survey-stack`): the survey and stack
skills, the plugin's instance helper (gone since JSW-133: `./stack` hands out its own numbers), `stack-resources.sh`,
`stack-trial.sh` (both in the stack plugin since JSW-131), the executor's instance claim, the statuscheck rows. Slice 4a built 2026-11-25 (`feature/onboarding-runs`): `SetupRun`, the `setup_run` Dagster job,
headless `claude -p` runs of the survey and the stack skills with their live transcript and cancel on the Setup tab. Slice 4b
built 2026-11-26 (JSW-3): `core/permit_mcp.py` and `RunAsk`; a run's questions and the tools it may not use alone come up
as cards on its step, its clock pauses while one waits, and an unanswered one expires after an hour (the skill then takes
its recommendation, marked assumed). Slice 4c's "Ask for changes" built 2026-11-26 (JSW-4): a finished step's latest
run can be revised by a run that resumes its session (`--resume`) with the human's note. 4c's viewer built 2026-11-26
(JSW-5): `core/transcript.py` gives setup runs and synced conversations (Claude and Muse) one entry format; the
Setup step and a conversation's page (`/projects/<slug>/conversations/<id>`) read it in one viewer (Markdown,
folded tool calls, a decided ask under its call); the Survey step renders the stack document with its Mermaid diagram.
Slice 4 is done; 5 and 6 are not started. **Since JSW-132** the two skills are the stack plugin's, `/stack:survey` and
`/stack:build` (jira-sdlc's own are gone): the document is `stack.d/STACK.md`, with the members it decided; the skills
commit on local branches (`stack/survey`, `stack/build`) and never push; jira-sdlc delivers each branch as its PR (the
app at the run's end, `repos.sh deliver`); and a build whose trial still fails ends `STACK WRITTEN, TRIAL FAILED: <step>
<branch>`, a failed run. The sections below are the design as built, brought up to date where JSW-132 changed it. Slice 1 (registration, team config,
secrets, the statuscheck checklist) is in [architecture.md §8](architecture.md#8-onboarding-replaces-running-jst-install-by-hand).
Work branch: `feature/onboarding-survey-stack` in both members.

## 1. The goal

**Every new issue gets a worktree with a fully working environment.** It has its own
database, ports and env files, and is started for the executor, so it can test against a
running app. Several issues run side by side on one machine, together with every other
managed project's instances.

To get there, onboarding has to learn two things about a project, then produce three:

| Learn | Why |
| -- | -- |
| **How to run more than one copy:** for each resource, whether it is shared, its own copy, copied in, or absent | so an issue's branch can't break the main checkout or another issue (a migration, a queue, a port) |
| **What kind of project it is:** its *repo layout* and its *run pattern* | the layout picks the plugin's flow; the pattern picks the shape of the stack |

| Produce | Where, in the target repo |
| -- | -- |
| the stack document: components, resources by place, a diagram, open questions | `stack.d/STACK.md` (JSW-132) |
| the stack tool, against stack contract 3 (the stack plugin's `/stack:build`) | `./stack` + `stack.d/` at the root |
| no hook: the executor, the reviewer's cleanup, the QA skill and the app run `./stack`'s verbs themselves (`start --instance auto --kind issue`, `teardown`; JSW-133) | — |

## 2. Decisions (2026-11-24)

| # | Decision |
| -- | -- |
| D1 | **One skill, two front ends.** The survey and the stack are plugin skills that work from a terminal in the project. The web app runs the same skills headless. The skills come first. |
| D2 | ~~**The instance number comes from the issue key**~~ **Superseded by JSW-31: the instance number is the worktree's claim** (§5). The plugin's instance helper picked it once (the key's hash when free, else the next free N) and claimed it under a lock; everything after read the claim. *Since JSW-133 `./stack` itself takes it (`--instance auto`: the lowest free N of the kind's range) and the owner file is the record.* Why: two keys can share a hash (two of 7 live issues about 8 % of the time with 250 numbers), and then the second issue had no instance while every tool that recomputed the hash (a teardown, the web app's row, its Stop and Wipe) acted on the first issue's (JSW-27 and JSW-29 both got 120, 2026-11-27). It still works without the web app, which records each row's claim, along with the ports across projects. |
| D3 | **The executor starts the issue's instance** in step 1 (bootstrap + start), fail-soft as the hook is today. Teardown stays a human decision. |
| D4 | **Files**: the stack document (`stack.d/STACK.md` since JSW-132, beside the stack; it was in `.jst/` before); `./stack` + `stack.d/` at the repo root, as the contract requires. |
| D5 | **The outputs land as a branch + PR to `development`**, reviewed like any change. They never go straight into the main checkout. **No Jira issue** for a setup step: the branches are `stack/survey` and `stack/build` (JSW-132: the stack plugin commits on them and never pushes; jira-sdlc pushes them and opens the PRs), and you merge the PR yourself. This is a choice, not a limit: by the survey, the tokens are set (secrets come before the checklist). |
| D6 | **Order**: survey skill → stack skill + trial → the web's runs engine (setup runs first) → instances in the web → executor/assigner/reviewer runs from the web. Runs come before instances, which reverses the earlier build order in architecture.md §11. |
| D7 | **Pilots** (revised): **survey** on jira-sdlc-web, CTA and THS, all three of which already have a contract v1 `./stack` (CTA's and THS's written through ControlFreak). Each survey must reach what that stack already does. **Stack from scratch** on SUB (sublimationapp: submodules, only a hand-written `.jst/bootstrap.sh`). The **trial** runs against CTA's and THS's existing stacks. |
| D9 | **An instance's database starts empty + migrated** (plus the project's seed or fixtures command, if it has one), unless the survey records that you chose a copy of the main one. |
| D10 | **Stale instances are reported, never removed automatically**: statuscheck and the web app's sweep list them, and you tear them down (§5). |
| D11 | **Deferred**: Windows (contract v1 is bash; the hook's `.ps1` twin says "not supported", WSL works), and git-ignored member repos (the survey records the layout and recommends converting to submodules; none of the pilots needs it). |
| D12 | **One `./stack` per project serves both ControlFreak and jira-sdlc**, with one instance range. The two tools never run at the same time, so they share `INSTANCE_MIN..MAX`; the plugin's instance helper refused an N whose instance home another checkout still owns (a stopped, not torn-down instance of either tool). No rename, no sub-range. A hook's own instance kind (THS's `.instance.env`) retires when the stack skill makes the hook a wrapper. *Superseded by item 410 (stack contract 2): one aligned range per kind (issues, playgrounds, jobs, the trial), N by rule, the owner file the one record; ControlFreak's copy is no constraint.* |
| D8 | **Two skills, the survey and the stack** (since JSW-132 the stack plugin's `/stack:survey` and `/stack:build`), not one skill with phases (§4). |

## 3. What we take from where

| From | What | How |
| -- | -- | -- |
| ControlFreak `plugins/controlfreak/skills/space-init/survey/` (`method.md`, `template.md`) | how to read a repo, the share/own/copy/absent test, the document's sections, the Mermaid diagram | copied into the survey skill, adapted (§4.1); header `copied from controlfreak@7af306f` |
| CF `space-init/instances/` (`stack-contract.md`, `spec.md`, `host.md`, `README.md`, `patterns/*`, `examples/vite-spa/`) and `space-init/stack.md` | stack contract v1, the rules for writing a stack, the five pattern pages, a tested example | copied into the stack skill's references |
| CF `pipeline/trial.py` | the trial lifecycle and leak check | ported to a plugin script (§4.3), so a terminal user has it too |
| CF `core/host_resources.py`, `core/stack_resources.py` | free-block finder, `resources.conf` validation | survey/stack skills: a plugin script; web: copied into `core/` |
| CF `pipeline/adapters/claude.py`, `worker_proc.py`, `setup_run.py`, `permit_mcp.py` | headless `claude -p` launch, process group + heartbeat + cancel, the setup-run pattern, questions and permissions as UI cards | copied into the web (§6) |
| CF `frontend/src/blocks/conversations/`, `core/transcript.py` (already here), `usePagedRead.ts` | the conversation viewer and the live follow | copied into the web (§6) |
| plugin `docs/parallel-instances/` (`RUNNING-MULTIPLE-COPIES.md`, `python.md`, `react.md`, `docker-compose.md`) | the hook contract, the asset table, three worked stacks | already in the plugin; the skills cite them |
| old checkout `drafts/parallel-instances-multi-repo-workers/` | multi-repo with a broker, host workers and a GPU lock; members as worktrees or symlinks; seeding the DB from a dump; the bugs its trials found | becomes the sixth pattern page, and its bug tables become the stack skill's checklist |

**Left in ControlFreak:** the worker clone as a third place, the plan/task/attempt
lifecycle, the `cf` CLI, `setup.yml` (commands, checks, network allowlist), and the adopt/merge
step. D5 replaces the last one.

## 4. The plugin side (slices 2–3)

**Why two skills (D8).** The survey and the stack run one after the other, but they are two
different jobs with a human gate between them:

```
/stack:survey ──► stack.d/STACK.md ──► PR merged (you confirm) ──► /stack:build ──► ./stack + trial ──► PR merged
```

- **The handoff is one confirmed document.** The two skills share nothing else, so
  `stack.d/STACK.md` must hold everything the stack needs: components and their ready-when
  checks, ports, each resource's place, how an instance's database is seeded. When the stack
  skill would have to guess, the template is missing something.
- **They need different expertise.** The survey is a system architect's work: read a system,
  name its parts, decide what is shared and what gets its own copy, ask the few questions
  that matter. The stack is a shell scripter's work: idempotent bash, exit codes, process
  groups, port blocks, compose projects, leak checks. Each skill carries its own playbook
  (CF's survey method vs the contract, the pattern pages and the trial-found bugs).
- **They need different tools.** Each skill's frontmatter has its own `allowed-tools`. The
  survey reads, asks, and commits one file. The stack needs broad Bash and Docker access for
  the trial. A single skill would run the survey with the stack's permissions.
- **They trigger on different requests.** "Document this project's architecture" and "write
  the stack scripts" are different descriptions; one combined description matches both less
  precisely.
- **Each is useful alone.** A survey is onboarding documentation even for a project that
  never gets a stack. The stack can be built from a `STACK.md` written by hand.

What two skills cost, and how the skills cover it: you have to know the order.
- The survey ends by naming the next step.
- The build refuses to start without a confirmed document.
- The shared pieces (the resource checks, the trial) live in the stack plugin's `skills/_shared/scripts/` (JSW-131);
  the instance numbers are `./stack`'s own (JSW-133).

### 4.1 The survey (`/stack:survey`): write `stack.d/STACK.md`

A new skill, interactive by default. It reads the repo "as a new team member would",
in CF's order:
1. README/docs
2. manifests
3. compose files and Dockerfiles
4. settings and `.env.example`
5. CI
6. any existing stack, bootstrap or `.jst/` script (knowledge only)
7. the git-ignored paths (paths only, never their contents)

It then asks only what the repo can't tell it: one `AskUserQuestion` call with at most 4
questions, each with its evidence and a recommendation. Typical questions:
- should an instance's database start empty and migrated (the default, D9), or as a copy of
  the main one? A copy brings the main DB's queued jobs with it (the old draft's warning), so
  the stack must then clear them before the instance's workers start.
- which shared services does the main checkout keep running?
- where does a secret an instance needs come from?

**Places.** CF has three. jira-sdlc has two, plus one for later:

| Place | What it is |
| -- | -- |
| **Main checkout** | the human's checkout of `development`; the stack runs with no `--instance` |
| **Issue worktree (instance N)** | `<WORKTREES_DIR>/worktree-<KEY>`: the executor writes code *and* runs the instance here |
| *Playground* (later) | a worktree with no issue (`./stack clone`, architecture.md §7) |

**Project type: two separate classifications.**

| Repo layout (picks the plugin's flow) | Detected from | Plugin today |
| -- | -- | -- |
| `single` (a monorepo counts as single) | no `JST_MEMBERS` | supported |
| `submodules` | `JST_MEMBERS` (set by jst-install 2e), never `.gitmodules` alone: SUB's members have SSH URLs, which CF's relative-URL rule would call vendored | supported (`repos.sh`) |
| `ignored-members` (git-ignored clones of other repos) | ignored top-level folders that are git repos | not supported: the survey records it and recommends converting to submodules (the draft's `MEMBER_LAYOUT=ignored` is the fallback) |

| Run pattern (picks the shape of the stack) | Typical instance |
| -- | -- |
| `toolchain` | no services: a venv or `node_modules` per worktree, no `./stack` (`STACK SKIPPED`) |
| `vite-spa` | one dev server on `PORT_BASE + N`, `strictPort` |
| `spa-api` | an API + an SPA with a dev proxy and relative URLs; its own DB |
| `compose-services` | a compose project `<prefix>-iN`, a subnet, static IPs, its own volumes |
| `submodule-workspace` | the above, across members provisioned by `repos.sh` |
| `multi-repo-workers` | host workers, a shared broker with topics and groups named per instance, a serialized scarce resource (GPU) |

**Document sections** (CF's template, adapted):
- What it is
- **Project type** (layout + pattern, and the evidence for each)
- Components (component, what it does, runs as, listens on, ready when)
- **Resources in two places** (resource, main checkout, instance N, why)
- Diagram (a Mermaid `flowchart` with one subgraph per place)
- What the stack needs from the host (ports per instance, subnet, names, prerequisites, shared services)
- What the executor can check with nothing running (tests, lint, type checks)
- Open questions
- Changes

**Lands as** (JSW-132): a worktree `<STACK_WORKTREES_DIR>/worktree-stack-survey` on the local branch
`stack/survey`. The skill commits only `stack.d/STACK.md` and never pushes. Its last line is
`SURVEY WRITTEN <branch>`, the marker a headless run reports (`contracts/setup-markers.txt`), and the host
delivers the branch as a PR to `development` (D5): the app at the run's end, a terminal user with
`repos.sh deliver`. It never writes in the main checkout. A later run (re-survey) updates the
document and adds a line under Changes. Its final report names the next step:
`/stack:build`, once the PR is merged.

`allowed-tools`: reading files, git (worktree, commit), and `AskUserQuestion`; no push and no `gh`.
It needs no Docker and doesn't start any services.

### 4.2 The build (`/stack:build`): write `./stack` and `stack.d/`

A new skill. **It starts only from a confirmed document.** When `stack.d/STACK.md` isn't on
`development` (its PR is unmerged, or there is no survey), it stops and sends you to
`/stack:survey`. When the document's *Open questions* aren't all answered, it lists
them and stops. Otherwise it reads the document and the pattern page that matches, then
writes:

- `./stack` with the marker on line 2: `# stack-contract: 3` (JSW-131: the stack plugin's contract,
  `plugins/stack/skills/_shared/contract.md`; version 2 added the main checkout's `clone`, `discard`
  and `update` and the instance ranges per kind, version 3 gave it neutral names and `./stack`'s own
  instance numbers, `--instance auto`; a stack under an older marker (contract 2 or before) is
  regenerated by `/stack:build`). Its verbs are `start`, `stop`, `teardown`, `status` and
  `bootstrap`, each taking `[--instance N|auto]` (`auto` with `--kind issue|job` where the checkout holds none).
  - `start` waits until everything answers and ends with `{"instance": N, "urls": {…}}` on the last
    stdout line; `status`'s first line is `instance: N (owner: <path>)`, `instance: main` or `instance: none`.
  - Exit codes: 0 done, 1 a step failed, 2 refused before touching anything, 3 `teardown`
    while running.
  - Steps are reported as `::step::<name>` on stderr.
- `stack.d/resources.conf`: `NAME_PREFIX`, the instance ranges (`ISSUE_RANGE`, `PLAYGROUND_RANGE`,
  `JOB_RANGE`, `TRIAL_RANGE`: aligned power-of-two blocks, stack contract 3), `SUBNET`, `PORT_BASE`,
  `PORT_COUNT`, `PORTS_PER_INSTANCE`. A free block is proposed by the resource script
  (§4.3), checked against every registered project's `resources.conf`, the host's listening
  ports, docker networks and the ephemeral range.
- `stack.d/README.md`: what the stack does and why (CF's `spec.md`).
- No `.jst/bootstrap.sh` / `.jst/teardown.sh`: a stack project has no hooks (JSW-133); the executor, the reviewer's
  cleanup, the QA skill and the app run `./stack` themselves (§4.4). jira-sdlc removes them (JSW-137): delivering the
  build (`repos.sh deliver`, at the run's end) commits the removal of whichever of them (and their `.ps1` twins) the
  branch tracks, when its `./stack` is under contract 3, so the build's PR carries it. The stack plugin never touches
  them, and the survey never asks about them (no card, no Open question).
- The contract's environment (`STACK_INSTANCE_HOME`, `STACK_MAIN_CHECKOUT`, `STACK_WORKTREES_DIR`) is optional and has
  defaults (`~/.local/state/<prefix>/i<N>`, the main worktree, `<main checkout>-worktrees`). jira-sdlc sets only
  `STACK_WORKTREES_DIR`, for `clone`.

The skill never runs `./stack` itself, only `bash -n` and `shellcheck`. Then it runs the
trial (§4.3). When the trial fails, it fixes and re-runs, at most twice per run. It
lands the same way as the survey: the local branch `stack/build`, delivered by the host as a PR to
`development` (members first, each member it changed with its own `stack/build`). For a `toolchain`
project it writes no `./stack` (`STACK SKIPPED <branch>`). When the trial can't run, because a service in
`SHARED_PORTS` (the main checkout's broker or database) isn't running or the human said not to, it never
starts it itself: it ends with `STACK WRITTEN, TRIAL NOT RUN: <reason> <branch>`, which the app delivers as a
draft PR and the Stack tab shows as "Written, not tried" (JSW-2). When the trial still fails after the run's
two fix rounds it ends with `STACK WRITTEN, TRIAL FAILED: <step> <branch>` (JSW-132): the branch keeps its
commits and the trial's logs, the app shows a failed run with the step and delivers nothing, and the two ways
on are another build run (it continues on the branch, with two fresh rounds) or a fix by hand on the branch and
the trial alone (`stack-trial.sh --ref <sha>`).

`allowed-tools`: what the survey has, plus Bash for the trial (Docker, ports, processes)
and `shellcheck`.

### 4.3 The scripts (the stack plugin's `skills/_shared/scripts/`, since JSW-131)

| Script | Does |
| -- | -- |
| `stack-trial.sh [--ref <sha>] [--instance N]` | CF's lifecycle, as TRIAL_RANGE's lowest free N, run in a throwaway detached worktree at the commit, with these steps: `bootstrap` → `start` (the URLs line) → each URL answers → `start` again (idempotent) → `teardown` while running must exit 3 → `stop` (ports free) → `start` → `stop` → `teardown` → `teardown` again → leak check (no processes, listeners, containers, networks or volumes named `<prefix>-iN`); then the main checkout's `clone`, `discard` and `update` in a scratch main checkout. Prints a markdown report |
| `stack-resources.sh propose --prefix <p> [--services K] [--range <KIND>=<a-b>]… [--subnet] [--current <conf> [--keep-base]] [--other <conf>]…` / `check [<conf>] [--other <conf>]…` | CF's `host_resources` + `stack_resources` checks, in shell, against the other projects' `resources.conf` (`STACK_CONFS`: the web app passes its registry's). `propose` writes the default ranges (trials 2-3, jobs 4-7, playgrounds 8-15, issues 16-31; `--range` sets one apart), `PORTS_PER_INSTANCE` the K long-running services rounded up to a power of two and a block of 32 × that; `--current` is the project's own file (its instances' listeners aren't a clash), `--keep-base` keeps its `PORT_BASE` when the block still fits. `check` prints the Resources page's rows (`keys`, `port_block`, `subnet`, `other_conf`, `others`) |

There is no instance script any more (JSW-133): `./stack` hands out its own numbers (`--instance auto --kind
issue|job`, the owner file in N's home its one record), and reports the one a checkout holds (`./stack status
--instance auto`'s first line).

### 4.4 Changes to the existing skills and scripts

- **Executor step 1a** (D3; JSW-133). With a contract-3 stack it runs
  `./stack start --instance auto --kind issue` itself (no hook): `./stack` takes the lowest free N of `ISSUE_RANGE`
  (or the one the worktree holds) and ends on `{"instance": N, "urls": …}`, which the executor reports. It stays
  fail-soft. A project with no stack keeps its hand-written hook, with the six `JST_*` variables.
- **Teardown**: no skill runs it (D3). The reviewer's report, where it says the worktree
  can go (`templates/review-report.md`), says: `./stack stop --instance auto`, then `./stack teardown --instance auto`
  in it first (a project with no stack: its own `.jst/teardown.sh`). Removing a worktree with a running instance leaks
  containers and ports.
- **statuscheck**: new INFO rows:
  - `stack_doc`: `stack.d/STACK.md` present, with its layout, pattern and members (JSW-132);
  - `stack`: the contract marker, a valid `resources.conf`, the instance ranges.

  No `instance` row and no `bootstrap` row for a stack project since JSW-133 (`./stack status --instance auto` says
  the N).

  The web app's checklist row map adds them (a contract change, made in the same issue).
- **jst-install 4e** stops sending people to write the hook by hand. It offers
  the stack plugin's `/stack:survey`, then `/stack:build` (JSW-132).

## 5. Instances and their numbers (D2, superseded by JSW-31, then by item 410, then by JSW-133)

- **`./stack` hands out N from its kind's range** (stack contract 3, the contract's "Instance numbers"). Instance 0 is
  the main checkout. `resources.conf` gives each kind an aligned power-of-two block (here, the stack plugin's
  defaults since JSW-136: issues 16-31, playgrounds 8-15, jobs 4-7, the trial 2-3; the rest spare). `./stack start --instance auto --kind issue` (the
  executor's step 1a, and the app's Start on a row with no N) takes the lowest free N of `ISSUE_RANGE`, `--kind job`
  a job's of `JOB_RANGE`, and `./stack clone` a playground's of `PLAYGROUND_RANGE`. The owner file in N's home,
  created exclusively, is the one record: no hash, no lock, no registry, no claim or release verb. A checkout keeps the
  N its owner file names until its teardown, which frees it.
- **Nothing recomputes N.** The row reads it from `./stack status --instance auto`'s first line; Stop, Tear down and
  Wipe first check that N's owner file still names the row's worktree. Until JSW-31 they hashed the key: two keys
  that shared a number then acted on one instance. A worktree holding none shows "no instance yet"; a full range is
  the start's refusal (exit 2, `full:`). Numbers from before the ranges keep their N until torn down.
- **Stale instances are reported, not removed** (D10). An instance is stale when its owner
  worktree is gone, or when containers, networks or volumes named `<prefix>-iN` have no
  instance home. statuscheck's `instance` row (in the main checkout: `stale_instances`) lists
  them with the command to run: `./stack teardown --instance N`. The web app's sweep
  shows them with a teardown button.
- **Ports and names** come only from `resources.conf` and N (a contract rule), so two
  projects never overlap. The web app checks this when a project is registered and whenever
  a `resources.conf` changes (architecture.md §7's table becomes data, not prose).

## 6. The web side (slices 4–6)

### 6.1 Slice 4: the runs engine, with setup runs as its first user

| Piece | Copied from CF | Here |
| -- | -- | -- |
| `Run`, `RunTurn` (architecture.md §5) and a `SetupRun` | `SetupRun` | a run of the survey or the stack skill for a project; holds its PR url (its branch's delivery's, JSW-132), the document draft, and the trial report |
| launch | `adapters/claude.py:build_setup_command` | `claude -p --output-format stream-json --verbose --session-id <uuid> --plugin-dir $JSW_PLUGIN_ROOT --plugin-dir $JSW_STACK_PLUGIN_ROOT`, the prompt on stdin (`/stack:survey [note]`), the project's settings as the stack plugin's options (`STACK_BASE`, `STACK_WORKTREES_DIR`, `STACK_MEMBERS`, `STACK_CONFS`), cwd = the project's main checkout (the skill makes its own worktree); at its end the app delivers the step's own branch, `stack/survey` or `stack/build` (`repos.sh deliver`, which takes no other), run as the landing's pushes are (the SSH agent's socket and the proxy variables reach it); a marker naming any other branch is the run's error, nothing delivered |
| process | `worker_proc.py` | its own process group, a heartbeat every 30 s, cancel kills the group, the timeout pauses while a question waits |
| questions and permissions (4b, built) | `permit_mcp.py` (stdlib only) | `--permission-prompt-tool mcp__jsw__permit`; `AskUserQuestion` → a question card; tool prompts → permission cards; setup runs always ask the human. The run's own token (in its `0600` MCP config, removed when it ends) files its asks at `setup-runs/<id>/asks/`; the human answers with a staff session. `JSW_ASK_TIMEOUT_S` (3600) |
| follow | `usePagedRead.ts` (3 s), transcript endpoints | the stream file is the truth: `data/runs/<id>/stream.jsonl` |
| viewer (4c, built) | `blocks/conversations/` (`TranscriptView`, `ConversationView`, `AskCard`, …), `patterns/content` (`MarkdownText`, `MermaidDiagram`) | `views/shared/TranscriptView` over `core/transcript.py`'s entries, for setup runs and the synced history alike; `MarkdownText` on `react-markdown` (CF's MDX could evaluate expressions in model text); `MermaidDiagram` loaded on first use, strict mode |
| follow-up (4c, built) | `--resume <session id>` | "Ask for changes" on a setup step queues a revision run (`SetupRun.revises`): the same session id, the human's note in `STACK_REVISION_PROMPT` (make the changes on the same branch and commit them, never push: the app delivers the branch again, so the same PR updates; ask if unclear; end with the marker). Only the step's latest run, once it ended with a session |

**The Setup tab** gains two steps after the checklist:
- **Survey**: run it, follow it live, answer its questions, then read the rendered
  `STACK.md` with the Mermaid diagram (CF's `MermaidDiagram`).
- **Stack**: run it, follow it, read the trial report.

Each step offers "Ask for changes" (a revision turn). Its state comes from git: confirmed
when its PR is merged into `development`. The app shows the PR and doesn't merge it (D5).

### 6.2 Slice 5: instances

Three issues, in order: 5a (JSW-6) the rows and a read-only tab, 5b (JSW-7) start, stop and
teardown, 5c (JSW-8) the cross-project resources view.

| Piece | Copied from CF | Here |
| -- | -- | -- |
| rows (5a, built) | — | `Instance` (architecture.md §5), written by `core/instances.py`: an issue worktree is one whose branch is `feature/<KEY>-…` or `hotfix/<KEY>-…` (another tool's worktree, CF's `cf/<KEY>`, is not); N and its owner from the first line of `./stack status --instance auto` in the worktree (JSW-133; none: "no instance yet"; several: an `error` until a human tears one down; never the key's hash, which two keys can share: JSW-31), the home the contract's, stale numbers from the owner files (an owner that no longer exists), the state from that status's exit code (`running`; `stopped` or `absent` by whether the instance home holds more than logs; `no_stack` when the worktree's branch predates the stack; `error`), its output kept. Conflicts: N owned by another checkout (`held`); two worktrees can't share an N, each being its own claim (`shares_n` went with JSW-31). Every 15 min after the git sync (`sync_instances`), and on a staff refresh (`sync_instances_project`: git, then instances). The stack gets an allow-listed environment (`stack_env`), no `STACK_INSTANCE_HOME`/`STACK_MAIN_CHECKOUT` (the contract's defaults, the same home the executor uses) |
| tab (5a, 5b, built) | — | the project's Instances tab: per worktree N, issue, state, conflicts, the facts, the status report; "Read them now" for staff; Start / Stop / Tear down / Wipe for staff (each off with the server's reason, teardown and wipe confirmed; the wipe's confirm lists what goes and warns when the issue isn't Done), the last op with its log, the URLs as links |
| ops (5b, built) | `pipeline/instance_ops.py` | `InstanceOp` (`core/instance_ops.py`, the `instance_op` job, one per queued op; one live op per instance; a queued one Dagster never took is given up after 10 min, a running one whose heartbeat stopped after 45 s, by `core/liveness.py`'s rule, at the next op's queueing or the sweep every minute, JSW-19): start = `./stack start --instance auto --kind issue|job` (JSW-133: the N the worktree holds, else the lowest free one of its kind's range, which ./stack records; a refusal shows the stack's reason: `full:`, several held; a playground's own N, `--instance N`); stop; teardown (only when stopped, confirmed); a stop, teardown or wipe first reads N's owner file and refuses unless it names the row's worktree (JSW-31). Allow-listed env, a `0600` log per op under the home's `logs/` scrubbed against the instance's own env file only (the app never reads `.jst/…local.env`), the URLs from the last line, the failed step from `::step-failed::`. A start refuses while `stack` or `stack.d/` differ from the worktree's commit (CF's SEC-016). A stale instance (its worktree gone) is torn down from the main checkout. After the op the instance is read again; a teardown frees N itself. **Wipe** (JSW-14), once an issue is done: the plugin's `repos.sh remove-check` first (`safe=yes`, else nothing is touched), then the teardown, `git worktree remove --force`, the local issue branch (`git branch -D`; never the remote one) and the instance home; refused while running or while an executor or reviewer run holds the worktree, and no such run starts during one. Its log is under `<JSW_DATA_ROOT>/instance-ops/`; the row is kept as `wiped`, read-only (JSW-26; the op keeps `left`; events `instance_op.finished` with `left`, `instance.gone` with `wiped_by`) |
| resources (5c, built) | — | `core/resources.py`: each project's `stack.d/resources.conf` (read by the contract's grammar, only to show it) and the plugin's `stack-resources.sh check` of it, with `JST_STACK_CONFS` = every other registered project's conf plus `JSW_STACK_CONFS_EXTRA` (stacks the registry doesn't hold: ControlFreak's); the rows kept on `Project.resources`, checked with the instance sync. Workspace → **Resources**: per project its prefix, range, block, subnet, the main checkout's ports, the claimed N's with their ports, the check; a FAIL row is a clash, flagged there and on the project's Instances tab. architecture.md §7's table became this page |

Setup runs' conversations (from `worktree-stack-survey` and `worktree-stack-build`) read as
provenance `unknown` for now. A `setup` provenance is a nice-to-have, not part of any slice.

### 6.3 Slice 6: skill runs from the web

Assigner, executor and reviewer runs use the engine from slice 4. An executor run's instance
is the one from slice 5. The assigner's plan confirmation and the reviewer's questions come
up as question cards (headless `AskUserQuestion` through `permit_mcp`).

Three issues: 6a (JSW-10) the executor, 6b (JSW-11) the assigner, 6c (JSW-12) the reviewer.

| Piece | Here |
| -- | -- |
| the engine (6a, built) | slice 4's `SetupRun` is now `Run` (the same table: kinds `survey`, `stack`, `executor`), with `issue_key`, `checkout_path` (where it runs; blank = the main checkout) and `instance`. A Setup step runs one at a time per project; an executor run, one at a time per worktree, beside the others. A run's own endpoints serve every kind: `projects/<slug>/runs/<id>/stream/`, `…/cancel/`, `…/revise/`, `…/asks/<ask>/answer/` (the `setup/runs/…` ones stay) |
| the environment (6a, built) | every run's process gets an allow-list (the stacks' basics, `SSH_AUTH_SOCK` for git over SSH, `ANTHROPIC_*`, `CLAUDE_CONFIG_DIR`, proxies, plus `JSW_RUN_ENV_PASS`), never the app's database credentials or Django secrets: an executor runs the project's code, tests and `./stack` |
| the reviewer (6c, built) | `/jira-sdlc:jira-task-reviewer [notes]` in the issue's worktree, from its row on the Instances tab, below the executor: "Run the reviewer…" (staff, an optional note), followed live with its cards. It shares the worktree's lane with the executor (one run per worktree). Its verdict is the `jsw/review` record it posts on each head (JSW-87, read at its end by `core/records.py`): `outcome` (`approved` / `changes_requested`) and `marker`; its report (the last result naming its PRs) gives the PRs. Its old verdict line (`APPROVED — …`) is gone (JSW-93). "Ask the reviewer…" resumes its session with a question (`REVIEW_PROMPT`). When it ends the app syncs Jira (a rejection moved the issue back to In Progress; Done only if you said so) |
| the assigner (6b, built) | `/jira-sdlc:jira-task-assigner <request>` in the main checkout, from the top of the Instances tab: "Plan work…" (staff, the request), followed live with its cards. It shares the main checkout's lane with the Setup steps (one run at a time per project: all of them pull the base branch and cut worktrees). An open question in prose ends its run; "Reply…" resumes the session with the answer (`REPLY_PROMPT`). Its report starts with `Assignment report`; the run keeps the issue keys the report names (`issue_keys`), and when it ends the app syncs Jira, git and the instances, so its issues and worktrees appear |
| the executor (6a, built) | `/jira-sdlc:jira-task-executor [notes]` in the issue's worktree, from its row on the Instances tab: "Run the executor…" (staff, an optional note), followed live with its question and permission cards, "Stop the run", "Ask for changes…" (a revision in the same session and worktree). It has no marker line: its PR is the last pull request its report links; when it ends, the app syncs Jira, git and the instances, so the issue's status, the branch and the instance the hook started read as they are |

## 7. Slices, and when each is done

| Slice | Member | Done when |
| -- | -- | -- |
| 2. The survey skill | plugin | it writes the stack document for **jira-sdlc-web**, **CTA** and **THS**. Each document matches the stack the project already has (components, resources by place, ports, the diagram). It opens a PR to `development`. Skill-size and doc-link checks pass |
| 3. The stack skill, `stack-trial.sh`, the instance helper (gone with JSW-133), the executor/hook/statuscheck changes | plugin (+ web's checklist row map) | the trial passes on the existing stacks of jira-sdlc-web, CTA and THS, unchanged. For **SUB**, from scratch: survey → stack → trial green. An executor run on a SUB issue comes up with its own instance and reports its URLs; a second issue runs beside it; teardown leaves no leaks |
| 4. Runs engine + setup runs + viewer | web | the survey step for CTA and the stack step for SUB can be run, followed, answered and revised from the Setup tab; cancel works; the conversation shows in the viewer |
| 5. Instances | web | CTA's issue instances appear with N, state and URLs; start/stop/teardown work from the UI; a resource clash between two projects is flagged |
| 6. Skill runs | web | an executor run started from the UI on a CTA issue ends with a PR and a running instance |
| — THS | both | its survey describes the `multi-repo-workers` pattern its stack already follows (broker shared and named per instance, GPU serialized), and an executor run on a THS issue gets a working instance |

## 8. Open questions

Answered on 2026-11-24: setup branches (D5), seeding (D9), stale instances (D10),
Windows and ignored members (D11), pilots (D7), one or two skills (D8), two tools on one
stack (D12).
