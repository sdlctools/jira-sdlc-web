# QA plan: JSW-63 — Jobs, slice 2: a Jobs section (every project's jobs, job kinds as added skills with cards), New job from a kind or a prompt, jobs on Active

## Instance

- N: the worktree's (`instance.sh lookup` in the worktree; 103 when this plan was written)
- URLs: frontend `http://i<N>.localhost:<frontend port>` · api `http://i<N>.localhost:<api port>` (`./stack status --instance <N>` prints both)
- Start: `./stack start --instance <N>` from the workspace root
- Login: the instance's UI-check staff user (`JSW_UI_CHECK_USER` in the main checkout's `jira-sdlc-web/backend/.env.local`; its password is `JSW_UI_CHECK_PASSWORD` there, never shown)

## Setup

1. From the worktree root, make a scratch project holding two skills in its own `.claude/skills/` (one declares the
   jsw job contract, one doesn't), and four jobs in the instance's own database. None of them is in a state the step
   mover acts on (a plan waiting, stopped, done), so no run is queued and nothing is spent:

   ```bash
   N=$(bash jira-sdlc-plugin/plugins/jira-sdlc/skills/_shared/scripts/posix/instance.sh lookup --checkout "$PWD" | sed -n 's/^instance=//p')
   R="$HOME/.local/state/jsw/i$N/qa-kinds/repo"; mkdir -p "$R/.claude/skills/qa-review" "$R/.claude/skills/qa-plain"
   git -C "$R" init -q -b main 2>/dev/null; git -C "$R" -c user.name=qa -c user.email=qa@localhost commit -q --allow-empty -m first
   printf -- '---\nname: qa-review\ndescription: Reviews the scratch repo, read-only.\nmetadata:\n  jsw-job: "1"\n---\n\n# QA review\n' >"$R/.claude/skills/qa-review/SKILL.md"
   printf -- '---\nname: qa-plain\ndescription: A skill written before jobs.\n---\n\n# QA plain\n' >"$R/.claude/skills/qa-plain/SKILL.md"
   ( set -a; . "$HOME/.local/state/jsw/i$N/env"; set +a; cd jira-sdlc-web/backend/server \
     && ../../venv/bin/python manage.py shell -c "
   from core.models import Job, Project
   p, _ = Project.objects.get_or_create(slug='qa-kinds', defaults={'name': 'QA kinds', 'repo_path': '$R'})
   plan = [{'id': 'a', 'title': 'A', 'size': 10, 'brief': 'Read it.', 'role': 'reviewer'}]
   rows = [('QA kinds: plan', 'plan_ready', ''), ('QA kinds: stopped', 'stopped', ''), ('QA kinds: done', 'done', ''),
           ('QA kinds: prompt', 'plan_ready', 'Find why the scratch sync stalls.\nRead its logs first.')]
   for title, state, prompt in rows:
       j = Job.objects.create(project=p, title=title, skill='' if prompt else 'qa-review', prompt=prompt, drive='fresh',
                              by='qa', state=state, plan_proposed=plan, stop_reason='the qa stop' if state == 'stopped' else '')
       print(title, j.pk)" )
   ```

   It prints the four titles with their ids; `<P>` below is the id of "QA kinds: prompt".

## Steps

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | sign in, then look at the sidebar | an entry "Jobs" under "Workspace", after "Issues" | screenshot | `jira-sdlc-web/frontend/src/views/main/navItems.ts` |
| 2 | click "Jobs" | the address is `/jobs/list`; heading "Jobs"; two tabs "Jobs" (selected) and "Kinds"; sections "Waiting on you (2)" (rows "QA kinds: plan" and "QA kinds: prompt"), "Done (1)" ("QA kinds: done"), "Failed (1)" ("QA kinds: stopped", state "Stopped"); each row's Project reads "QA kinds"; the prompt job's Runs cell reads "Prompt" | screenshot, console | `jira-sdlc-web/frontend/src/views/jobs/JobsMain.tsx`, `jira-sdlc-web/frontend/src/views/jobs/JobProgress.tsx`, `jira-sdlc-web/frontend/src/views/jobs/JobWhat.tsx`, `jira-sdlc-web/backend/server/core/jobs.py` |
| 3 | click the "Kinds" tab | the address is `/jobs/kinds`; a button "Add kind…"; either "No job kind yet." or the kinds already in the instance's copied database | screenshot | `jira-sdlc-web/frontend/src/views/jobs/KindsTab.tsx` |
| 4 | click "Add kind…", type `qa-review` in "Skill", click "Check" | a green note "Found (project qa-kinds)" with the path ending `qa-kinds/repo/.claude/skills/qa-review` and "Declares the jsw job contract." | screenshot, network | `jira-sdlc-web/frontend/src/views/jobs/KindsTab.tsx`, `jira-sdlc-web/backend/server/core/job_kinds.py` |
| 5 | type `--since 2026-11-01` in "Arguments", pick "The app: one manager conversation, resumed step by step" in "Who drives", click "Add it" | a message "Kind qa-review added."; a card "qa-review" with the purpose "Reviews the scratch repo, read-only.", Skill `qa-review`, Invoked as "/qa-review", jsw job contract "Declares the jsw job contract.", Seats "manager: Manager · agents: Reviewer", Arguments `--since 2026-11-01`, Jobs started "0" | screenshot | `jira-sdlc-web/frontend/src/views/jobs/KindsTab.tsx`, `jira-sdlc-web/backend/server/core/job_kinds.py` |
| 6 | click "Add kind…", type `qa-plain` in "Skill", type "Plain review" in "Title", click "Add it" | a card "Plain review" (name `qa-plain`) whose jsw job contract reads "Doesn't declare the jsw job contract: the app's steps tell its manager the verbs." | screenshot | `jira-sdlc-web/frontend/src/views/jobs/KindsTab.tsx` |
| 7 | click "Add kind…", type `no-such-skill`, click "Check" | a red note "Skill not found" naming the places looked in (each ending `/.claude/skills/no-such-skill`); clicking "Add it" leaves the dialog open with the refusal "skill no-such-skill: no SKILL.md at …" beside the buttons; then "Cancel" | screenshot | `jira-sdlc-web/backend/server/core/job_kinds.py` |
| 8 | on the "Plain review" card click "Edit", change "Agents' role" to "Executor", click "Save" | a message "Kind qa-plain saved."; the card's Seats read "manager: Manager · agents: Executor" | screenshot | `jira-sdlc-web/frontend/src/views/jobs/KindsTab.tsx` |
| 9 | click the "Jobs" tab, then "New job…" | a dialog "New job" with "Project" (empty: "Pick a project"), "Start from" with "A kind" selected, "Kind", "Arguments", "Title", "Who drives", "Team"; no field named "Skill"; "Start the job" is disabled | screenshot | `jira-sdlc-web/frontend/src/views/jobs/NewJobDialog.tsx` |
| 10 | pick "QA kinds" in "Project", then "qa-review" in "Kind" | "Arguments" reads `--since 2026-11-01`, "Who drives" reads "The app: one manager conversation, resumed step by step", the helper under Kind reads "Reviews the scratch repo, read-only."; "Start the job" is enabled | screenshot | `jira-sdlc-web/frontend/src/views/jobs/NewJobDialog.tsx` |
| 11 | pick "A prompt" in "Start from" | "Kind" and "Arguments" are gone; a "Prompt" box with the helper "The instruction its manager follows in every step, as a skill would be: it is kept with the job."; "Start the job" is disabled until text is typed; then click "Cancel" (starting a job spends a model: the start is covered by the tests) | screenshot | `jira-sdlc-web/frontend/src/views/jobs/NewJobDialog.tsx` |
| 12 | open `<frontend>/projects/qa-kinds/jobs`, click "New job…" | the same dialog without a "Project" field; then "Cancel" | screenshot | `jira-sdlc-web/frontend/src/views/jobs/JobsTab.tsx` |
| 13 | open `<frontend>/projects/qa-kinds/jobs/<P>` | heading "QA kinds: prompt"; under it "A prompt job: its instruction is below."; a section "Its instruction" reading "Find why the scratch sync stalls." and, on the next line, "Read its logs first." | screenshot | `jira-sdlc-web/frontend/src/views/jobs/JobMain.tsx` |
| 14 | open `<frontend>/active` | a section "Jobs" first, with rows for "QA kinds: plan" and "QA kinds: prompt" ("Plan waits for you") and "QA kinds: stopped" ("Stopped"), each with Project "QA kinds" and Cost so far "—"; no row for "QA kinds: done" | screenshot | `jira-sdlc-web/frontend/src/views/issues/ActiveMain.tsx`, `jira-sdlc-web/frontend/src/views/jobs/JobProgress.tsx` |
| 15 | click the "QA kinds: stopped" row | the job's page `/projects/qa-kinds/jobs/<its id>` | screenshot | `jira-sdlc-web/frontend/src/views/issues/ActiveMain.tsx` |
| 16 | open `<frontend>/jobs/kinds`, click "Remove" on "Plain review", then "Remove" in the dialog | the dialog reads "Its 0 job(s) stay readable; the skill stays where it is."; a message "Kind qa-plain removed."; the card is gone | screenshot | `jira-sdlc-web/frontend/src/views/jobs/KindsTab.tsx`, `jira-sdlc-web/backend/server/core/job_kinds.py` |
| 17 | open `<frontend>/he/jobs/kinds` | the page reads right to left; the tabs "עבודות" and "סוגים"; the "qa-review" card's name and skill read left to right | screenshot | `jira-sdlc-web/frontend/src/locales/he.ts` |

## Coverage

| Done when | Steps |
| -- | -- |
| 1. A Jobs entry in the sidebar with two tabs: Jobs (every project's jobs by state, each linking to its page; New job picking the project) and Kinds (each kind's card; Add kind); the project's Jobs tab stays | 1, 2, 3, 9, 12; and `views/jobs/jobs.test.tsx` ("the Jobs section") |
| 2. A kind = a skill added on purpose + its card; no scanning; added by name or path; checked (exists, frontmatter, the jsw job contract); the card's fields; edit and remove (a removed kind leaves its past jobs readable) | 4, 5, 6, 7, 8, 16; and `core/tests/test_job_kinds.py` (bare name, plugin, path invoked or followed, edit and remove with its jobs kept) |
| 3. New job: a kind (its defaults filled in, changeable) or a prompt; a prompt job runs the same machinery, its instruction kept and shown on the job page; the free-text skill field goes | 9, 10, 11, 12, 13; and `test_job_kinds.py` (`test_a_prompt_job_runs_the_same_steps…`, `test_a_kinds_defaults_fill…`), `jobs.test.tsx` (the start's body) |
| 4. The Active page: running and paused jobs, one row each: project, title, state ("running 3 of 9 agents", "paused, resumes at …", "plan waiting for you"), cost so far, a link | 14, 15 (the plan and stopped states; Setup runs no agent, as a live job would queue a model run); and `views/issues/activeJobs.test.tsx` (running, paused, plan waiting) |
| 5. jsw: `jsw job kinds`, `jsw job start --kind NAME \| --prompt-file F` (`--skill` goes), documented in §14 and `docs/agent-operations.md` | none in a browser: `jsw.test.sh` (§12, jobs), `jira-api-reference.md` §14, the workspace's `docs/agent-operations.md` *Jobs* |
