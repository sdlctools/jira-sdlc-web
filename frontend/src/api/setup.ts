/**
 * Onboarding (docs/architecture.md §8, slice 1): register a project, its team config, its
 * write-only secrets and the statuscheck checklist (`backend/server/core/setup_views.py`).
 * Every write needs a staff session; a secret's value is sent, never received.
 */
import { ApiError, apiRequest } from "./client";
import type { WorkerProfile } from "./profiles";
import type { Project, TranscriptEntry } from "./types";

const send = (method: "POST" | "PUT", body?: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: body === undefined ? undefined : JSON.stringify(body),
});
const at = (slug: string, rest: string) => `/projects/${encodeURIComponent(slug)}/${rest}`;

/**
 * The team file's keys (`.jst/jira-sdlc-tools.env`). The branches and the members are not among them (JSW-148,
 * JSW-151): they are `stack.d/stack.conf`'s (`StackBranches`, `StackMembers`).
 */
export const TEAM_KEYS = [
  "PROJECT_KEY",
  "STATUS_TODO",
  "STATUS_IN_PROGRESS",
  "STATUS_IN_REVIEW",
  "STATUS_DONE",
] as const;
export type TeamKey = (typeof TEAM_KEYS)[number];
/** Optional: left out, the file keeps its line (JSW-37: the site is the project's; the profile it runs on). */
export type TeamConfigValues = Record<TeamKey, string> & { JIRA_ACCOUNT_URL?: string; JST_CREDENTIALS?: string };

/** The local file's keys (`.jst/jira-sdlc-tools.local.env`), in the form's order. */
export const LOCAL_KEYS = [
  "WORKTREES_DIR",
  "JIRA_ACCOUNT_URL",
  "GITHUB_PAT_TOKEN",
  "JIRA_ASSIGNER_EMAIL",
  "JIRA_ASSIGNER_TOKEN",
  "JIRA_EXECUTOR_EMAIL",
  "JIRA_EXECUTOR_TOKEN",
  "JIRA_REVIEWER_EMAIL",
  "JIRA_REVIEWER_TOKEN",
] as const;
export type LocalKey = (typeof LOCAL_KEYS)[number];

/**
 * A repo's base and production branch (JSW-148, JSW-151): its `stack.d/stack.conf`'s `BASE_BRANCH` and
 * `PRODUCTION_BRANCH`, the one record (the stack plugin's survey writes it). Both "" and `error` the reason, naming
 * /stack:survey, when it records none.
 */
export type StackBranches = { base: string; production: string; error: string };
/** A workspace's members (JSW-151): its `stack.d/stack.conf`'s `MEMBERS`; [] for a single repo, and when unreadable (`error`). */
export type StackMembers = { members: string[]; error: string };

export type Submodule = { name: string; path: string; url: string; branch: string };

export type Inspection = {
  repo_path: string;
  origin: string;
  branches: string[];
  current_branch: string;
  submodules: Submodule[];
  jst: { present: boolean; team_config: TeamConfigValues | null; local_env_present: boolean };
  stack_branches: StackBranches;
  registered: { slug: string; name: string } | null;
  suggested: { slug: string; name: string; jira_key: string };
};

export type TeamConfig = {
  path: string;
  exists: boolean;
  values: TeamConfigValues;
  /** The branches, read-only here: `stack.d/stack.conf`'s, never the team file's. */
  stack_branches: StackBranches;
  /** The members, read-only here: `stack.d/stack.conf`'s, never the team file's (JSW-151). */
  stack_members: StackMembers;
  submodules: string[];
  branches: string[];
  /** The branches origin has, as last fetched (`refs/remotes/origin/*`): no network call. */
  remote_branches: string[];
  /** `git status --porcelain` lines for `.jst/`: what is still uncommitted there. */
  uncommitted: string[];
};

/** `set` (a value of the user's), `placeholder` (still the plugin template's), `unset`. Never the value. */
export type SecretState = "set" | "placeholder" | "unset";

export type Secrets = {
  path: string;
  exists: boolean;
  /** Octal, `"0600"`; null without the file. */
  mode: string | null;
  private: boolean;
  ignored: boolean;
  tracked: boolean;
  keys: { key: LocalKey; state: SecretState; secret: boolean }[];
  /** How much of the credential group the file sets: any of it makes the file their source, and then all seven. */
  credential_group: "none" | "all" | "partial";
};

/** statuscheck's `credentials` row (JSW-37): where the project's credentials come from, never a value. */
export type CredentialSource =
  | { source: "project"; profile: null; detail: string }
  | { source: "profile"; profile: string; path: string; via: string; owners: string[]; detail: string }
  | { source: "error"; profile: string | null; detail: string; remedy: string };

/** A complete profile whose owners include the project's GitHub owner. */
export type CredentialOffer = { name: string; owners: string[]; default: boolean; private: boolean };

export type CheckRowStatus = "OK" | "FAIL" | "WARN" | "INFO";
export type CheckRow = { name: string; status: CheckRowStatus; detail: string; remedy: string; role: string | null };
export type SectionId = "tooling" | "github" | "jira" | "healthcheck" | "issue" | "other";
export type SectionState = "ok" | "warn" | "fail" | "unchecked" | "info";
export type CheckSection = { id: SectionId; state: SectionState; rows: CheckRow[] };

export type StatusCheck = {
  id: number;
  status: "queued" | "running" | "done" | "failed";
  requested_by: string;
  created: string;
  started: string | null;
  finished: string | null;
  plugin_root: string;
  plugin_sha: string;
  error: string;
  titles: Record<string, string>;
  sections: CheckSection[];
  /** The main checkout's base branch against origin's, as fetched when the check ran; null when either is missing. */
  base_sync: { base: string; ahead: number; behind: number } | null;
  /** The credentials row, parsed; null before a check, or with a plugin before JSW-37. */
  credentials?: CredentialSource | null;
};

/** A setup step the app does once a human confirms it (`core/setup_actions.py`), run by Dagster. */
export type SetupActionKind = "base_branch" | "workflow_trial";

export type BaseBranchStep = { id: "probe" | "track" | "create" | "push"; outcome: "done" | "failed"; detail: string };
export type TrialStep = { key: string; status: string; outcome: "already" | "moved" | "not_offered" | "error"; detail: string };

export type SetupAction = {
  id: number;
  kind: SetupActionKind;
  status: "queued" | "running" | "done" | "failed";
  requested_by: string;
  created: string;
  started: string | null;
  finished: string | null;
  /** What the human confirmed: `{base, production, remote}`, or `{key, statuses: [{key, name}]}`. */
  params: { base?: string; production?: string; remote?: string; key?: string; statuses?: { key: string; name: string }[] };
  /** What happened: the branch's steps, or the trial's issue, steps and deletion. */
  results: { steps?: (BaseBranchStep | TrialStep)[]; issue_type?: string; issue_key?: string; deleted?: boolean; delete_detail?: string };
  error: string;
};

export type SetupActions = Record<SetupActionKind, SetupAction | null>;

/** A plugin onboarding skill run headless for the project (`core/setup_runs.py`, docs/onboarding.md §6.1). */
export type SetupRunKind = "survey" | "stack" | "release";  // release: /stack:release (JSW-143)
/** Every kind of run: the Setup tab's steps, and the executor in an issue's worktree (slice 6a); `qa` (JSW-51) the QA
 * skill in an issue's worktree, with Claude in Chrome. */
export type RunKind = SetupRunKind | "executor" | "assigner" | "reviewer" | "qa" | "manager" | "agent"  // a job's two (JSW-62)
  /** Convert to issue (JSW-123): the assigner's playground mode, in a playground's worktree. */
  | "convert"
  | "playground"  // a playground's chat turn (JSW-124)
  | "task";  // an agent of a job of version 2

/** The kinds that run in an issue's worktree (`instances/<id>/runs/`). */
export type InstanceRunKind = "executor" | "reviewer" | "qa";

/** A QA run's outcomes (JSW-51), from its marker: `QA PASSED 3/3`, `QA FAILED 1/3: …`, `QA INCOMPLETE 2/3: …`,
 * `QA NOT NEEDED: …`. */
export const QA_OUTCOMES = ["qa_passed", "qa_failed", "qa_incomplete", "qa_not_needed"] as const;
export type QaOutcome = (typeof QA_OUTCOMES)[number];

/** A subagent a run went on without (`core/run_subagents.py`); `parent`: the subagent that started it, "" for the session. */
export type UnfinishedSubagent = { id: string; description: string; state: "limit" | "failed" | "stopped" | "lost"; parent: string };

/**
 * How a run that ended goes on, as the server judges it (`core/go_on.py`, JSW-177), the one place that does. `from`: the run
 * whose conversation goes on, an earlier one when this run ended before it had any; null when none has. `how`: `resume`, it
 * stopped on the usage limit; `continue`, it stopped short, or what was asked after it never started; `changes`, it finished;
 * `start`, there is no conversation. `refused`: why it can't now, "" when it can.
 */
export type GoOn = { from: number | null; how: "resume" | "continue" | "changes" | "start"; refused: string };

export type SetupRun = {
  id: number;
  kind: RunKind;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  requested_by: string;
  note: string;
  created: string;
  started: string | null;
  finished: string | null;
  session_id: string;
  exit_code: number | null;
  /** What the skill's last line reported: its document or stack written, written but its trial not run, written but its
   * trial still failing after the run's fix rounds (JSW-132: a failed run, its branch kept), skipped, or not. */
  outcome: "" | "written" | "untried" | "trial_failed" | "skipped" | "not_written" | "approved" | "changes_requested" | "resolved" | "not_resolved" | "limit_stopped"
    /** It reached its context limit (`core/context_limit.py`): an interruption, its report says what is left to do. */
    | "context_limit"
    /** JSW-87: a reviewer run's heads carry a jsw/review status that isn't a record of this app (a look-alike). */
    | "record_invalid"
    /** JSW-123: a convert run's marker, `CONVERTED <KEY> <PR urls>` or `NOT CONVERTED: <reason>`. */
    | "converted" | "not_converted"
    /** JSW-128: an assigner run that ended done, once its issues are read from Jira: its report and issues; issues
     * with no `Assignment report` line; neither (it asked a question); the line and no issue. */
    | "planned" | "unmarked" | "asked" | "no_issues"
    | QaOutcome;
  marker: string;
  pr_url: string;
  /** A Stack tab step's (JSW-132): the local branch its marker names ("" for any other run, or none), and the step a
   * failed trial stopped at ("" unless `outcome` is `trial_failed`). */
  branch?: string;
  trial_step?: string;
  cost_usd: number | null;
  error: string;
  /** Its pending questions and permission requests: the run waits for the human (slice 4b). */
  waiting: number;
  /** The run whose session this one resumed with the human's changes (slice 4c); null for a new run. */
  revises: number | null;
  /** That one stopped short, and this one carries it on: no changes were asked for. */
  continues?: boolean;
  /** Who stopped it; "" when nobody did. */
  cancelled_by?: string;
  /** How it goes on; null while it is queued or running. */
  go_on: GoOn | null;
  /** What to know before it goes on, when its conversation ended more than a day ago: how many `days`, its issue's key when
   * that is Done, its backlog request when that had failed. Null when it ended since, or doesn't go on. */
  ended_long_ago?: { ended: string; days: number; issue_done: string; request_failed: number | null } | null;
  /** Its conversation takes a message now (worked out from `go_on`). */
  revisable: boolean;
  /** Why its question can no longer be answered (a backlog request stopped waiting for the reply, JSW-35); "" = it can. */
  reply_closed?: string;
  /** An executor run's issue, worktree and instance (slice 6a); empty for a Setup step's. */
  issue_key: string;
  checkout_path: string;
  instance: number | null;
  /** The issues an assigner run created (slice 6b; JSW-25: not every key its report names). */
  issue_keys: string[];
  /** When an assigner run's issues were read from Jira (JSW-144): null = not read yet, so `issue_keys` says nothing. */
  keys_kept_at?: string | null;
  /** A reviewer run a landing queued to review its landing PR (JSW-21): that landing's id; null otherwise. */
  landing_review: number | null;
  /** Its worker profile (JSW-20), as it is now; null = the CLI's default model (and every run from before). */
  profile: WorkerProfile | null;
  /** The model and effort its profile said when it was queued ("" = the CLI's default): what it ran with. */
  model: string;
  effort: string;
  /** A playground's chat turn: what the person fixed its subagents to; null = the same as the chat. */
  subagents?: { profile: WorkerProfile | null; model: string; effort: string } | null;
  /** The team it took its profile from (JSW-61): a team's name, `"built-in"` when no team applied, `""` when its
   * profile was picked for it or its kind has no role (survey, stack, handover). Absent from a server before it. */
  team?: string;
  /** The `--allowedTools` it was queued with (JSW-38): the fixed ones, then its project's and issue's rules, and a
   * revision's chain's "for this run" rules (`id`: the rule's row, or the ask that set a run rule). */
  allowed_tools: AllowedTool[];
  /** What this run itself cost, as reported: a revision's total less the run it resumed; null = unknown. */
  own_cost_usd: number | null;
  /** The session's running total, as Claude Code reports it (`cost_usd`). */
  session_cost_usd: number | null;
  /** Its cost from its own tokens at the Prices table's rates; null without prices or a stream. */
  tokens_cost_usd: number | null;
  /** A revision whose first request read less than half its session from the cache; null = not a revision, or unmeasured. */
  cache_missed: boolean | null;
  /** Resume or start fresh: what each would cost (a finished executor or reviewer run with a session); null otherwise. */
  followup: Followup | null;
  /** JSW-47: what its stream last showed (`{}` before its first line), updated live by `run.activity`. */
  activity?: RunActivity | Record<string, never>;
  /** When its stream last grew; null before its first line. */
  last_line_at?: string | null;
  /** A running run's stream quiet for the threshold: how many minutes (null otherwise, and while it waits on a card). */
  quiet_min?: number | null;
  /** The threshold, minutes (`JSW_RUN_QUIET_MIN`). */
  quiet_after_min?: number;
  /** It stopped on the usage limit (`outcome` `limit_stopped`): the window and when it resets; null otherwise. */
  limit?: RunLimit | null;
  /** It stopped on the usage limit and can be resumed after the reset (worked out from `go_on`). */
  resumable?: boolean;
  /** A queued resume waits for the reset: not started before this time. */
  not_before?: string | null;
  /** It resumes a run stopped on the usage limit. */
  limit_resume?: boolean;
  /** Once it ended: the subagents that stopped or failed in it and never finished since. Absent in a list of runs. */
  unfinished_subagents?: UnfinishedSubagent[];
  /** JSW-58: an ended run's numbers for its row; null while it runs (its activity has them) or when unmeasured. */
  summary?: RunSummary | null;
  /** The context warnings' thresholds, percent of the run's own `context_limit` (Settings → Prices). */
  context_levels?: ContextLevels;
  /** The warning it was sent (`run.context_high`): "", "warn" or "high". */
  context_warned?: "" | "warn" | "high";
  /** The station it runs on (this one's name). */
  station?: string;
  /** The PRs its report lists (JSW-42), kept at its end. */
  prs?: RunPr[];
  /** After how many minutes of work it gets its one notice (Setup, Run limits); null: none, not started, or a run from
   * before. Time never stops a run. */
  time_limit_min?: number | null;
  /** When that is: its start and those minutes, and what a card held it (`held_s`, seconds, as at its last beat). */
  notice_at?: string | null;
  held_s?: number;
  /** A running run past it, as at this read; else null. */
  over_time?: OverTime | null;
  /** How many tokens its conversation may hold before it is told to stop; null: no limit. */
  context_limit?: number | null;
  /** It was told of that limit; `by` once it ended there: `run`, it reported; `app`, it was ended first. Null: never. */
  context_stop?: ContextStop | null;
  /** An ended run's: whether its session has room for another round. */
  room?: SessionRoom | null;
};

export type OverTime = { limit_min: number; worked_min: number };
export type ContextStop = { at: string; context: number | null; limit: number | null; by?: "run" | "app" };
/** `little`: a round starts there only when it is asked for all the same; `none`: at its limit, none does. */
export type SessionRoom = { context: number | null; limit: number | null; state: "enough" | "little" | "none" };

export type ContextLevels = { warn: number; high: number };

/** Each model's tokens over a run (`core/run_costs.py` FIELDS). */
export type TokenTotals = { input: number; cache_read: number; cache_write_5m: number; cache_write_1h: number; output: number };

/** An ended run's numbers (JSW-58): `window` the one Claude Code reported (`reported`), else its model's (`model`),
 * else null (`""`); `share` context / window, null when either is unknown. */
export type RunSummary = {
  turns: number | null;
  context: number | null;
  window: number | null;
  window_source: "reported" | "model" | "";
  share: number | null;
  totals: Record<string, TokenTotals>;
};

/** A run's activity (`run.activity`, JSW-47): only its last tool's name and description, never transcript text. */
export type RunActivity = {
  at: string | null;
  tool: string;
  turns: number;
  /** The last request's whole prompt, tokens; null = unmeasured. */
  context: number | null;
  /** JSW-58: the last request's model, its context window (Settings → Prices; null = unknown) and context / window
   * (0–1; null when either is unknown). Absent on a run from before. */
  model?: string;
  window?: number | null;
  share?: number | null;
  /** How many tokens it may hold before it is told to stop; null: no limit. Absent on a run from before. */
  limit?: number | null;
  /** Its tokens at its model's prices; null = no prices (unknown, never 0). */
  cost_usd: number | null;
};

export type RunLimit = { window: string; resets_at: string | null };

export type AllowedTool = { rule: string; source: "fixed" | "project" | "issue" | "run"; id: number | null };

/** Dollars, API-equivalent, from the run's own tokens (`core/run_costs.py`). */
export type FollowupEstimates = {
  resume: { first_warm: number; first_cold: number; per_turn: number };
  fresh: { first: number; rediscovery: number; rediscovery_turns: number; per_turn: number; context: number };
};

export type Followup = {
  /** Its stream was read; `why` says why not. */
  measured: boolean;
  why: string;
  model: string;
  /** The Prices table has its model: without it, no estimate (never $0). */
  priced: boolean;
  /** The session's size, in tokens: the last request's input + cache read + cache write. */
  context: number | null;
  turns: number | null;
  last_request_at: string | null;
  /** Where the last request's time came from: `stream` (its timestamp) or `finished` (the run's end). */
  last_request_source: "stream" | "finished" | "";
  /** The cache is warm until then (the last request + 60 min). */
  warm_until: string | null;
  estimates: FollowupEstimates | null;
  /** K: dollars per 1% of the 5-hour window; null = dollars only. */
  window_k_usd: number | null;
  /** The badge's session sizes (Settings → Prices): a short fix (and the measured default) and a long one resume up to. */
  resume_limits: { short: number; long: number };
};

/** One of `AskUserQuestion`'s questions, normalized by the server (`q1`…). */
export type AskQuestion = { id: string; header: string; question: string; multi: boolean; options: { label: string; description: string }[] };
/** The human's answer to one question: options picked, and/or their own text. */
export type AskAnswer = { id: string; pick: string[]; text: string };

/** What a run asked while it ran (`core/asks.py`): a question, or a tool it may not use without the human. */
export type RunAsk = {
  id: number;
  kind: "question" | "permission";
  status: "pending" | "answered" | "allowed" | "denied" | "expired";
  /** The tool call that raised it, as the transcript names it. */
  tool_use_id: string;
  tool_name: string;
  input: Record<string, unknown>;
  questions: AskQuestion[];
  answers: AskAnswer[];
  reply: string;
  note: string;
  /** `human:<user>`, an agent's name (`manager-2 for admin`, JSW-41), `timeout`, `run ended`, `run cancelled`. */
  decided_by: string;
  decided_at: string | null;
  expires_at: string | null;
  created: string;
  /** What a human's allow also allowed (JSW-38): the rest of the run (`run`), or the project's runs (`project`). */
  scope: "" | "run" | "project";
  /** The rule that allow set, or the one that allowed it with no card. */
  rule: string;
  /** The rule a pending permission card offers to allow for the run or the project; "" when none fits the call. */
  proposed_rule: string;
  /** That rule is for a build or test command or a script: it would run whatever code the run has written. */
  proposed_rule_runs_code: boolean;
  /** The rule that allowed it with no card, and who set it when; null for a card. `own`: the app's own rule, set by nobody:
   *  the run read its own saved output (`own-output`), or a job's manager called `jsw`. */
  allowed_by: { rule: string; source: "run" | "project" | "issue" | "own"; set_by: string; set_at: string | null } | null;
};

export type AskScope = "run" | "project";
export type AskDecision = { answers: AskAnswer[] } | { allow: boolean; note: string; scope?: AskScope; rule?: string };

// release (JSW-143) is optional: a server from before it sends none, and the panel reads it as no run yet.
export type SetupRuns = Record<Exclude<SetupRunKind, "release">, SetupRun | null> & { release?: SetupRun | null; history: SetupRun[] };

/** One line of a run's transcript, read from its stream-json file. */
/** A setup run's transcript entry: the one format every transcript has (`core/transcript.py`). */
export type RunEntry = TranscriptEntry;

/** The JSON follow: the entries after byte `offset`, the new offset, and how many lines that read (JSW-42). */
export type RunStream = { entries: RunEntry[]; offset: number; lines?: number; status: SetupRun["status"]; run: SetupRun; asks: RunAsk[] };

/** A pull request a run's report lists (JSW-42). */
export type RunPr = { url: string; slug: string; number: number };

/** `GET runs/<id>/` (JSW-42): the run, what its end kept, and its asks. */
export type RunDetail = SetupRun & { report: string; prs: RunPr[]; usage: Record<string, unknown>; asks: RunAsk[] };

/** jst-install 3b: the board's own answers (`core/jira_board.py`). */
export type JiraProject = { key: string; name: string; type: string };
export type BoardStatus = { name: string; category: string };
export type Board = { key: string; statuses: BoardStatus[]; issue_types: string[] };

export type Setup = {
  checkout_present: boolean;
  jst_present: boolean;
  team_config: TeamConfig | null;
  secrets: Secrets | null;
  check: StatusCheck | null;
  actions: SetupActions;
  runs: SetupRuns;
  /** Why the plugin's statuscheck can't run here (missing, or before JST-331); null when it can. */
  plugin_problem: string | null;
  /** Why this app doesn't write the project's checkout ("" = it does): an instance, on any but its own (JSW-29). */
  read_only: string;
  credential_offers: CredentialOffer[];
  /** The credentials row of the latest finished check (the newest may still run). */
  credentials?: CredentialSource | null;
};

/** A refusal's per-field reasons (`{"error": …, "fields": {KEY: reason}}`); English, shown as data. */
export type FieldErrors = Partial<Record<string, string>>;

/** The per-field reasons a refusal carried, or none. */
export function fieldErrors(cause: unknown): FieldErrors {
  const body = cause instanceof ApiError ? (cause.body as { fields?: unknown } | null) : null;
  const fields = body?.fields;
  if (fields === null || typeof fields !== "object") return {};
  return Object.fromEntries(Object.entries(fields).filter(([, v]) => typeof v === "string")) as FieldErrors;
}

export const inspectRepo = (path: string) => apiRequest<Inspection>("/projects/inspect/", send("POST", { path }));

export const registerProject = (body: { slug: string; name: string; repo_path: string; jira_key: string }) =>
  apiRequest<Project>("/projects/register/", send("POST", body));

export const getSetup = (slug: string) => apiRequest<Setup>(at(slug, "setup/"));

export const getCheck = (slug: string) => apiRequest<StatusCheck | null>(at(slug, "setup/check/"));

export const requestCheck = (slug: string) => apiRequest<StatusCheck>(at(slug, "setup/check/"), send("POST"));

export const writeTeamConfig = (slug: string, values: TeamConfigValues) =>
  apiRequest<TeamConfig>(at(slug, "setup/team-config/"), send("PUT", values));

export const writeSecrets = (slug: string, values: Partial<Record<LocalKey, string>>) =>
  apiRequest<Secrets>(at(slug, "setup/secrets/"), send("POST", values));

/** Run on a credential profile (`null`: on the project's own credentials again); a check is queued. */
export const setCredentials = (slug: string, profile: string | null) =>
  apiRequest<Setup>(at(slug, "setup/credentials/"), send("POST", { profile }));

export const getJiraProjects = (slug: string) => apiRequest<{ projects: JiraProject[] }>(at(slug, "setup/jira-projects/"));

export const getJiraStatuses = (slug: string, key: string) =>
  apiRequest<Board>(at(slug, `setup/jira-statuses/?key=${encodeURIComponent(key)}`));

export const getActions = (slug: string) => apiRequest<SetupActions>(at(slug, "setup/actions/"));

export const requestAction = (slug: string, kind: SetupActionKind) =>
  apiRequest<SetupAction>(at(slug, "setup/actions/"), send("POST", { kind }));

/** A run's request body: `profile` only when one is picked for it (else the project's default for its role). */
const withProfile = <T extends object>(body: T, profile: number | null) => (profile === null ? body : { ...body, profile });

export const requestRun = (slug: string, kind: SetupRunKind, note: string, profile: number | null = null) =>
  apiRequest<SetupRun>(at(slug, "setup/runs/"), send("POST", withProfile({ kind, note }, profile)));

// A run's own endpoints serve every kind (`projects/<slug>/runs/<id>/…`, slice 6a).
export const getRunStream = (slug: string, id: number, offset: number) =>
  apiRequest<RunStream>(at(slug, `runs/${id}/stream/?offset=${offset}`));

/** A run and what its end kept (any project's: the id says which). */
export const getRun = (id: number) => apiRequest<RunDetail>(`/runs/${id}/`);

/** The survey's `stack.d/STACK.md` as its branch or PR has it, and where it was read; `text` null when none has it (slice 4c). */
export type SurveyDocument = { text: string | null; source: string };

export const getSurveyDocument = (slug: string) => apiRequest<SurveyDocument>(at(slug, "setup/document/"));

/** A repo's latest release (`core/releases.py`, JSW-143): its highest plain vX.Y.Z tag as last fetched. */
export type RepoRelease = {
  name: string;
  path: string;
  slug: string;
  /** false: its tags couldn't be read (never "no release"). */
  readable: boolean;
  latest: { tag: string; date: string; url: string } | null;
  releases_url: string;
};
/** A project's releases, read-only: the root first, then its members; what a workspace pinned at its latest release. */
export type ProjectReleases = {
  repos: RepoRelease[];
  pinned: { tag: string; url: string; members: { path: string; sha: string; version: string | null; url: string }[] } | null;
  source: string;
};

export const getReleases = (slug: string) => apiRequest<ProjectReleases>(at(slug, "setup/releases/"));

/** What the person was told before a revision and goes on with: `little_room`, its session has little room left; `anyway`,
 * that and a linked subagent at work in its worktree. */
export type ReviseOptions = { anyway?: true; little_room?: true };

export const reviseRun = (slug: string, id: number, note: string, options: ReviseOptions = {}) =>
  apiRequest<SetupRun>(at(slug, `runs/${id}/revise/`), send("POST", { note, ...options }));

export const answerAsk = (slug: string, runId: number, askId: number, decision: AskDecision) =>
  apiRequest<RunAsk>(at(slug, `runs/${runId}/asks/${askId}/answer/`), send("POST", decision));

/**
 * Resume after the reset (JSW-47): at once when the window has reset, else queued not before it. `now` (JSW-65): Resume
 * now, the user's word that the usage window is open: at once, a resume already queued is released, and every run
 * waiting for the window goes too.
 */
export const resumeRun = (slug: string, id: number, now = false, options: ReviseOptions = {}) =>
  apiRequest<SetupRun>(at(slug, `runs/${id}/resume/`), send("POST", { now, ...options }));

/** **Continue** (JSW-177): a run that stopped goes on in its session, told how it stopped and `note`, which may be empty. */
export const continueRun = (slug: string, id: number, note: string, options: ReviseOptions = {}) =>
  apiRequest<SetupRun>(at(slug, `runs/${id}/resume/`), send("POST", { note, ...options }));

/** Ask a run's session to resume its subagents that the usage limit stopped: a chat's next turn, another run's revision.
 * `little_room`: whoever presses was told that little room is left in it. */
export const askToResumeSubagents = (slug: string, id: number, options?: Pick<ReviseOptions, "little_room">) =>
  apiRequest<SetupRun>(at(slug, `runs/${id}/subagents/resume/`), send("POST", options));

export const cancelRun = (slug: string, id: number) => apiRequest<SetupRun>(at(slug, `runs/${id}/cancel/`), send("POST"));

/** Run the executor (or the reviewer, or QA) in the instance's worktree (staff): the queued run, or a refusal saying why
 * not. */
export const requestExecutorRun = (slug: string, instanceId: number, note: string, kind: InstanceRunKind = "executor",
  profile: number | null = null) =>
  apiRequest<SetupRun>(at(slug, `instances/${instanceId}/runs/`), send("POST", withProfile(kind === "executor" ? { note } : { note, kind }, profile)));

/** A playground's convert runs (JSW-123): the latest, and its history. */
export const getConvertRuns = (slug: string, instanceId: number) =>
  apiRequest<{ latest: SetupRun | null; history: SetupRun[] }>(at(slug, `instances/${instanceId}/convert/`));

/** Convert to issue (staff, JSW-123): the assigner's playground mode in the playground's worktree; `note` is what the
 * session was asked (context for the issue). The queued run, or a refusal saying why not. */
export const requestConvertRun = (slug: string, instanceId: number, note: string, profile: number | null = null, anyway = false) =>
  apiRequest<SetupRun>(at(slug, `instances/${instanceId}/convert/`), send("POST", withProfile({ note, ...(anyway ? { anyway } : {}) }, profile)));

/** Plan work with the assigner (staff): the queued run, or a refusal saying why not. */
export const requestAssignerRun = (slug: string, request: string, profile: number | null = null) =>
  apiRequest<SetupRun>(at(slug, "assigner/"), send("POST", withProfile({ request }, profile)));
