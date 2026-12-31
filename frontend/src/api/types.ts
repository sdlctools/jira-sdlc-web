/**
 * The API's shapes (`backend/server/core/serializers.py`, `core/overview.py`), as the screens
 * read them. Unmeasured is not zero: a metric the profiler couldn't read is `null`.
 */

import type { QaOutcome, RunActivity, RunKind, RunSummary, SessionRoom, SetupRun } from "./setup";
import type { RequestStatus } from "./backlog";
import type { TeamChange, TeamRef } from "./teams";
import type { IssueKind } from "../lib/workspace/issuePath";

export type ProjectCounts = {
  commits: number;
  issues: number;
  /** `null` when the project's sessions are not collected at all. */
  conversations: number | null;
  branches: number;
  worktrees: number;
};

export type Project = {
  id: number;
  slug: string;
  name: string;
  repo_path: string;
  jira_key: string;
  jira_url: string;
  statuses: string[];
  /** `submodules` when the project's `stack.d/stack.conf` names members (`MEMBERS`, JSW-151). */
  kind: "single" | "submodules";
  members: string[];
  remote: string;
  default_base_branch: string;
  production_branch: string;
  current_branch: string;
  tip_sha: string;
  commit_count: number | null;
  collects_conversations: boolean;
  imported_at: string | null;
  synced_at: string | null;
  jira_synced_at: string | null;
  jira_full_synced_at: string | null;
  conversations_synced_at: string | null;
  counts: ProjectCounts;
};

export type Worktree = { path: string; head: string; branch: string; locked: boolean; prunable: boolean };

/** What was seen of an instance (slice 5a): `./stack status`'s exit code, then its home (`core/instances.py`). `wiped`
 * and `gone` are kept rows (JSW-26): the app's Wipe finished, or the worktree was removed outside the app. */
export type InstanceState = "running" | "stopped" | "absent" | "stale" | "no_stack" | "error" | KeptState;

/** A kept instance's state: read-only, never read again (JSW-26). */
export type KeptState = "wiped" | "gone";

/** `held`: N's owner is another checkout. Two worktrees never share an N: each row's is its own (its owner file, JSW-31). */
export type InstanceConflict = { kind: "held"; with: string };

export type InstanceAction = "start" | "stop" | "teardown" | "wipe";

/** One start, stop, teardown or wipe (JSW-14) asked for from the Instances tab (slice 5b), run by Dagster. */
export type InstanceOp = {
  id: number;
  /** `make`: a job's environment's (JSW-101) or a playground's (JSW-122), never asked for from the tab. */
  action: InstanceAction | "make";
  status: "queued" | "running" | "done" | "failed";
  requested_by: string;
  /** Why the app itself asked for it: `landed`, a landed issue's stop (backlog item 181); "" for anybody else's. Absent
   * from a server before it. */
  reason?: string;
  prior_state: string;
  created: string;
  started: string | null;
  finished: string | null;
  exit_code: number | null;
  /** The stack's `::step-failed::` marker: the step a failed op stopped at. */
  failed_step: string;
  error: string;
  urls: Record<string, string>;
  /** A wipe: what it couldn't remove once the worktree went (JSW-26). */
  left: string[];
  has_log: boolean;
};

/** `removed`: the log was in the instance home, which a wipe removed (JSW-26). */
export type InstanceOpLog = { text: string; truncated: boolean; error?: string; removed?: boolean };

export type Instance = {
  id: number;
  /** `job`: a job's dedicated environment (JSW-101), whose row is its job's, not an issue's. */
  kind: "issue" | "playground" | "job";
  /** A job's environment: its job; null (or absent, before JSW-101) for an issue's row. */
  job?: { id: number; title: string; state: string } | null;
  /** A playground (JSW-122): its name, and whether its make has said where its worktree is; null for any other row. */
  playground?: PlaygroundInfo | null;
  /** How many turns its playground chat has (JSW-124): a converted playground's issue view shows the chat when it has
   * any. Absent from a server before it. */
  chat_turns?: number;
  /** How many leads' subagents were linked to it as a playground: its issue view keeps them, with or without a chat.
   * Absent from a server before them. */
  linked_agents?: number;
  worktree_path: string;
  branch: string;
  issue_key: string;
  n: number | null;
  state: InstanceState;
  owner: string;
  home: string;
  status_exit: number | null;
  status_text: string;
  conflicts: InstanceConflict[];
  urls: Record<string, string>;
  checked_at: string;
  last_op: InstanceOp | null;
  /** Why each action can't be asked for now ("" = it can), as the server decides. */
  refusals: Record<InstanceAction, string>;
  /** Its worktree's latest executor run (slice 6a). */
  last_run: SetupRun | null;
  /** Its worktree's latest reviewer run (slice 6c). */
  last_review: SetupRun | null;
  /** Its worktree's latest QA run (JSW-51); absent from a server before it. */
  last_qa?: SetupRun | null;
  /** The issue's Jira status as last synced ("" = not seen) and whether it is the project's Done (JSW-14). */
  issue: { status: string; done: boolean } | null;
  /** Its issue's latest landing (JSW-21). */
  last_landing: Landing | null;
  /** Why Merge can't be asked for now ("" = it can), as the server decides. */
  landing_refusal: string;
  /** The landed base tips its branch doesn't contain: it is behind (JSW-21). */
  behind: BehindTip[];
  /** The story machine's last answer for its issue (`repos.sh next`, kept per issue; JSW-93: it replaced the deleted
   * `repos.sh gate`'s `gate`); null when never read. `merged`: it read merged since the worktree's latest run, so its
   * PRs landed (by the app or by hand on GitHub) and Merge isn't offered. */
  machine: InstanceMachine | null;
  /** Merge conflicts (JSW-32), as `repos.sh conflicts` and the machine last read them. */
  merge: MergeConflicts;
  created: string;
  /** Wiped or gone (JSW-26): when, and who asked for the wipe ("" when gone). */
  retired_at: string | null;
  retired_by: string;
  /** A kept row's every op, newest first (its record, the wipe's among them); null for a live row. */
  ops: InstanceOp[] | null;
  /** Why this app doesn't act on the row ("" = it does): an instance acts only on its own worktree (JSW-29). Its
   * actions show disabled, with the hint, not hidden. */
  read_only: string;
  /** Its services, read from `./stack status`'s report and its URLs (`core.instances.services`): the playground page's
   * Services block. Absent from a server before it. */
  services?: InstanceService[];
};

/** One service of an instance's stack, as its status says (a line no contract fixes: one it can't read is left out). */
export type InstanceService = {
  name: string;
  /** Runs and answers; runs (no answer checked); not running; unknown (the instance doesn't run, or no line names it). */
  state: "answering" | "running" | "down" | "unknown";
  /** The page to open ("" for none: a database, a worker), and the URL its status checks ("" for none). */
  url: string;
  health_url: string;
  port: number | null;
  pid: number | null;
  /** The instance's app: the one to open first. */
  primary: boolean;
};

export type InstanceMachine = {
  /** As last read, `unknown` included (repos-next.txt's states). */
  state: string;
  /** The last state read completely: an unknown read never replaces it. */
  known: string;
  reason: string;
  read_at: string | null;
  /** Why the latest read failed ("" = it didn't): the answer is the one before. */
  error: string;
  merged: boolean;
  /** JSW-44: when the app found it merged with no landing of its own behind it (by hand on GitHub); null otherwise. */
  outside_at?: string | null;
};

/**
 * Merge conflicts (JSW-32). `paused`: nothing reviews, lands or merges the issue: the story machine (`repos.sh next`)
 * reads `conflict` (`conflict`, the question is open), or a resolution of it is under way (JSW-33); `reason` is the
 * machine's, or then that blocking reason (server English). `base`: the repos whose branch conflicts with its base, and the
 * files. `pairs`: another live issue's branch this one conflicts with (by its key): a warning, never a pause.
 * `error`/`errors`: what couldn't be read (unknown, not none).
 */
export type MergeConflicts = {
  paused: boolean;
  /** The machine reads `conflict` now: the card asks how to resolve it (JSW-33). */
  conflict: boolean;
  reason: string;
  /** `"<repo>:<path>"` (repo `.` = the root): files a human must resolve, grant or not; only while `conflict`. */
  sensitive: string[];
  /** The latest resolution of a pause (JSW-33); null when none. */
  resolution: Resolution | null;
  /** What answers `resolve-conflicts` for this issue now (the issue's grant, else the project's; may deny); null = none. */
  grant: Grant | null;
  /** `sensitive`: paths a human resolves; `recipes`: `"<recipe>:<path>"` a mechanical recipe resolves (`gitlink`,
   * `migration-number`). */
  base: { repo: string; against: string; files: string[]; sensitive: string[]; recipes: string[] }[];
  pairs: { repo: string; key: string; branch: string; files: string[] }[];
  errors: { repo: string; against: string; reason: string }[];
  error: string;
  checked_at: string | null;
  worktree: string;
};

/** A run as a resolution names it (JSW-33). */
export type RunBrief = { id: number; status: string; outcome: string; marker: string; error: string };

/**
 * **A grant** (JSW-33): a standing answer to the app's own question, per project and overridden per issue, allow or
 * deny, with an optional expiry. A cleared or expired one is kept for the record, never read as granted.
 */
export type Grant = {
  id: number;
  scope: string;
  level: "project" | "issue";
  issue_key: string;
  allow: boolean;
  /** What an allow allows where its scope has a choice: `merge`'s policy (`approved-green`, `approved`); else "". */
  value: string;
  set_by: string;
  set_at: string;
  expires_at: string | null;
  cleared_by: string;
  cleared_at: string | null;
  state: "active" | "cleared" | "expired";
};

/** `GET projects/<slug>/grants/?issue=<KEY>`: per settable scope, each level's grant in force and what resolves. */
export type GrantsPayload = {
  scopes: { scope: string; project: Grant | null; issue: Grant | null; effective: Grant | null }[];
  settable: string[];
  levels: string[];
  /** Newest first; cleared and expired ones included. */
  history: Grant[];
  /** The values a `merge` allow takes (JSW-44). */
  merge_policies?: string[];
  /** The values a `qa` allow takes (JSW-51). */
  qa_modes?: string[];
};

/**
 * **A way out of a merge-conflict pause** (JSW-33): the agent's (the executor in resolve mode) or a hand-made merge,
 * then its resolution review (a reviewer run). `resolving` and `reviewing` keep the issue paused; `failed` records the attempt
 * once the machine no longer reads conflict (review it again); `approved` lets the flow carry on.
 */
export type Resolution = {
  id: number;
  /** `abandoned`: a merge-screen session the user left (JSW-34); the card asks again. */
  status: "resolving" | "reviewing" | "approved" | "failed" | "abandoned";
  by: "agent" | "hand";
  /** Who asked ("" when a grant started it). */
  started_by: string;
  /** The grant that started it without asking. */
  grant: Grant | null;
  conflict: string;
  sensitive: string[];
  resolver_run: RunBrief | null;
  /** Null while it waits for the worktree. */
  review_run: RunBrief | null;
  error: string;
  created: string;
  finished: string | null;
  /** Made on the app's three-way merge screen (JSW-34), and pushed yet. */
  screen: boolean;
  pushed: boolean;
};

/** What the merge screen can do with a conflicted file: `text`, or why it can't show it (JSW-34). */
export type MergeFileKind = "text" | "binary" | "gitlink" | "symlink" | "deleted" | "too-large";

/** A conflicted file of the screen's merge: `resolved` once git no longer reads it unmerged (staged). */
export type MergeFileRow = { path: string; kind: MergeFileKind; reason: string; resolved: boolean };

/**
 * **The three-way merge screen** (`GET …/instances/<id>/merge-screen/`, JSW-34): the open session (a `hand` resolution,
 * `resolving`), each repo of its merge with its conflicted files (members first, the root `.` last; `waiting`: a member
 * whose merge starts once the one before it is saved), and why it can't act now.
 */
export type MergeScreen = {
  issue_key: string;
  branch: string;
  worktree: string;
  session: Resolution | null;
  /** An instance's app acts only on its own worktree (JSW-29): "" when it may act here. */
  read_only: string;
  /** Why the screen can't act now ("" when it can): a run, a landing or a wipe holds the worktree, not paused, … */
  refusal: string;
  repos: { repo: string; base: string; merging: boolean; waiting: boolean; committed: string; files: MergeFileRow[] }[];
  unresolved: number;
  can_save: boolean;
  pushed: boolean;
  error: string;
  merge: MergeConflicts;
};

/** One conflicted file: git's stages (`null` where a side has none) and the result as the worktree has it. */
export type MergeFile = {
  repo: string;
  path: string;
  kind: MergeFileKind;
  reason: string;
  resolved: boolean;
  base: string | null;
  ours: string | null;
  theirs: string | null;
  result: string | null;
  labels: { ours: string; theirs: string };
  /** The file's repo folder in the worktree: where `commands` run. */
  worktree: string;
  /** A file the screen can't edit, still unresolved: what to run in the worktree, one per choice (else empty). */
  commands: MergeCommand[];
};

/**
 * One way to resolve a file in the worktree (JSW-34): `cd <repo> && git …`, its paths shell-quoted. `ours` / `theirs`
 * take that side (a member pointer's names its `pointer`); `keep` keeps the file deleted on the other side (`side` the
 * one that changed it); `delete` removes it.
 */
export type MergeCommand = {
  choice: "ours" | "theirs" | "keep" | "delete";
  command: string;
  pointer?: string;
  side?: "ours" | "theirs";
};

/**
 * An instance as the issue view's read gives it (JSW-23): the instance it shows carries `behind` and
 * `landing_refusal`, which read git; the issue's other instances carry `null` there.
 */
export type IssueInstance = Omit<Instance, "behind" | "landing_refusal"> & { behind: BehindTip[] | null; landing_refusal: string | null };

/** What is going on for an issue now: a run waits on the human (`waiting`), something runs, or nothing. */
export type IssueLive = "waiting" | "running" | "";

/** Why an issue waits on the human: a run's question or permission, or a reviewer-approved issue not merged yet. */
/** `station` (JSW-46): a station's run waits on a card, answered on that station. */
export type IssueWaitingOn = "ask" | "conflict" | "approved" | "station" | "";

/** A station's badge on its copied work (JSW-46): its name, entry point and UI, and whether its copies may be behind
 * (`stale`: its pull stopped, `stopped` says why, or it hasn't answered for a while). */
export type StationBadge = {
  name: string;
  url: string;
  /** Its UI as this hub's browser reaches it; `""` when the hub doesn't know it. */
  web_url: string;
  stale: boolean;
  stopped: string;
  pulled_at: string | null;
};

/** A card on a station's run, as its copy keeps it. */
export type StationAsk = { id: number | null; kind: string; status: string; tool_name: string; questions: string[]; created: string | null };

/** A station's run, copied here read only (JSW-46, `core/station_copies.py`): acted on at its station. */
export type StationRun = {
  station: StationBadge;
  /** Its id on the station. */
  id: number;
  /** `<station>:<id>`. */
  global_id: string;
  kind: RunKind;
  status: SetupRun["status"];
  outcome: string;
  issue_key: string;
  issue_keys: string[];
  project_slug: string;
  requested_by: string;
  profile: string;
  model: string;
  effort: string;
  /** The team it took its profile from (JSW-61), as `SetupRun.team`; absent from a station before it. */
  team?: string;
  /** The session's running total; null when unmeasured. */
  cost_usd: number | null;
  own_cost_usd: number | null;
  pr_url: string;
  prs: { url: string; slug?: string; number?: number }[];
  report: string;
  error: string;
  asks: StationAsk[];
  /** What its stream last showed, as the station gave it (JSW-47; `{}` when it gave none). */
  activity?: RunActivity | Record<string, never>;
  /** An ended run's numbers, as the station gave them (JSW-58); null from a station before it. */
  summary?: RunSummary | null;
  /** Its cards pending while it runs. */
  waiting: number;
  created: string;
  started: string | null;
  finished: string | null;
  last_line_at: string | null;
  copied_at: string;
  /** The issue on the station's own UI; `""` without its web address. */
  link: string;
  read_only: true;
};

/** An issue's work in one read (`GET issues/<KEY>/work/`, JSW-23): its runs by key, with or without an instance. */
export type IssueWork = {
  key: string;
  project: { slug: string; name: string; jira_key: string; jira_url: string };
  /** As the Jira sync last saw it; null when it hasn't seen the issue yet. */
  issue: Issue | null;
  done_status: string;
  done: boolean;
  subtasks: { key: string; summary: string; status: string }[];
  /** JSW-73: the issue is a story (a Jira Story with features, under an Epic or not: JSW-75), whose page is /stories/<KEY>. */
  story: boolean;
  /** JSW-96: its Jira parent's kind, the page its link opens; "" without a parent. */
  parent_kind: IssueKind | "";
  /** The live one first, then the wiped and gone ones (JSW-26), each newest first. */
  instances: IssueInstance[];
  /** The instance the Stack and Landing tabs show (the newest, or the one asked for); null without one. */
  shown: number | null;
  /** Each kind newest first: the assigner runs whose report named the issue, its executor, QA (JSW-51) and reviewer runs. */
  runs: { assigner: SetupRun[]; executor: SetupRun[]; reviewer: SetupRun[]; qa?: SetupRun[] };
  /** Its QA (JSW-51); absent from a server before it. */
  qa?: IssueQa;
  /** Newest first. */
  landings: Landing[];
  conversations: Conversation[];
  where: { branch: string; worktree: string };
  prs: string[];
  /** The executor's and the reviewer's runs; `usd` null when none was measured. */
  cost: { usd: number | null; measured: number; runs: number };
  live: IssueLive;
  waiting_on: IssueWaitingOn;
  running: boolean;
  /** Why this app doesn't act on the issue ("" = it does): an instance, on any but its own worktree's (JSW-29). */
  read_only: string;
  /** Every station's copied runs of the issue (JSW-46), newest first; read only. */
  station_runs: StationRun[];
  /** Its stages, in order (JSW-57, `core/issue_stages.py`): derived on each read; absent from a server before it. */
  stages?: IssueStage[];
  /** The backlog request whose planned issues include this issue (or its parent), with its team (JSW-61); null for
   * none, absent from a server before it. */
  request?: IssueRequest | null;
};

/** The backlog request an issue was planned from (JSW-61): `project` its project's slug. */
export type IssueRequest = {
  id: number;
  title: string;
  status: RequestStatus;
  project: string;
  team: TeamRef | null;
  team_changes: TeamChange[];
};

/** A stage of an issue's flow (JSW-57): `pr_merged` stands for the three member stages in a single-repo project. */
export type IssueStageId =
  | "planned" | "approved" | "executor" | "qa" | "reviewer"
  | "member_prs" | "landing_review" | "landing_pr" | "pr_merged" | "resolution" | "done";

/** What the now stage asks of the user: approve the issue, answer card `ask`, answer on another station, start or
 * resume the role's run, review the changes requested (the executor's revision), merge, resolve the merge conflict,
 * look at QA's failures, move the issue to Done in Jira. */
export type IssueStageAction = "" | "approve" | "answer" | "station" | "start" | "resume" | "continue" | "revise" | "merge" | "resolve" | "qa" | "done";

/** Why a stage is skipped or unknown, or how a done one was done: `qa_<Run.qa state>`, `qa_off`, `not_recorded` (the
 * app has no record of it), `outside` (merged outside the app). */
export type IssueStageReason =
  | "" | "qa_none" | "qa_off" | "qa_no_browser" | "qa_no_plan" | "qa_refused" | "not_recorded" | "outside"
  /** A converted issue (JSW-123): its work done in a playground before the issue (executor), so no approval waited. */
  | "converted";

/** A stage's latest run, as the timeline reads it (`role` as the Timeline tab's). */
export type IssueStageRun = {
  id: number;
  kind: RunKind;
  role: "plan" | "build" | "resolve" | "qa" | "review" | "landing_review" | "resolution_review";
  status: SetupRun["status"];
  outcome: string;
  marker: string;
  /** `hub`, or the station that ran it (its read-only copy; `id` is its id there). */
  station: string;
  /** A station's run: the issue on its own UI ("" without its address). */
  link: string;
  /** Its own cost; null when unmeasured. */
  cost_usd: number | null;
  created: string;
  finished: string | null;
  limit_resume: boolean;
  not_before: string | null;
};

export type IssueStage = {
  id: IssueStageId;
  state: "done" | "now" | "next" | "skipped" | "unknown";
  /** `warning`: done, with something to look at (QA failed while only reported); `failed`: the now stage's latest try failed. */
  tone: "" | "warning" | "failed";
  /** Done: when; now: since when. */
  at: string | null;
  /** Who did it, as the timeline records it; null when nothing records it (Jira, a merge outside the app). */
  who: { name: string; kind: "user" | "agent" | "app" | "unknown" } | null;
  /** How many runs (a resolution: how many resolutions) it had: repeated ones don't add a stage. */
  count: number;
  run: IssueStageRun | null;
  landing: number | null;
  prs: { url: string; slug: string; number: number }[];
  /** The now stage, while something of it is going: its run's status, the landing, the user's merge screen. */
  doing: "" | "queued" | "running" | "landing" | "screen";
  action: IssueStageAction;
  /** `answer`: the card it waits on. */
  ask: number | null;
  /** Another station's run (JSW-46). */
  station: string | null;
  reason: IssueStageReason;
  /** What the records said: a failure's first line, the verdict asking for changes, the pause's reason, QA's reason. */
  note: string;
  /** The now stage's run stopped, which is no failure (JSW-177): on the usage limit (`resets_at`), because somebody
   * cancelled it (`by`), or at its context limit; null otherwise. */
  stopped?: { why: "limit" | "cancelled" | "full"; by: string; resets_at: string | null } | null;
};

/**
 * **An issue's QA** (JSW-51, `core/qa.py` `issue_state`): its setting (`mode`, and `from` the level whose grant says
 * it; "" = the default, off), the latest QA run, and what the latest executor run's end said. `current` is which of
 * the two is the word now: `run` (the QA run), else the executor's state ("" when nothing is known).
 */
export type IssueQa = {
  mode: "off" | "reported" | "required";
  from: "" | "project" | "issue";
  current: "run" | QaExecutorState | "";
  executor: QaExecutorSaid | null;
  run: QaRunBrief | null;
  /** This station's name, and whether it runs QA (Settings → QA). */
  station: string;
  station_enabled: boolean;
  /** QA required and an instance shown: why a reviewer run would be refused now ("" = it wouldn't); null otherwise. */
  hold: string | null;
};

/** What an executor run's end said about QA (JSW-51): `none` (its report said "QA: none, because …"), `no_plan`, `off`
 * (QA off for the project), `no_browser` (this station doesn't run QA), `refused` (the QA run couldn't be queued), or
 * `queued` (`run`, the QA run queued). */
export type QaExecutorState = "queued" | "none" | "no_plan" | "off" | "no_browser" | "refused";

export type QaExecutorSaid = {
  id: number;
  state: QaExecutorState;
  plan?: string;
  reason?: string;
  station?: string;
  run?: number;
};

export type QaRunBrief = {
  id: number;
  status: SetupRun["status"];
  outcome: SetupRun["outcome"];
  marker: string;
  created: string;
  finished: string | null;
  heads: Record<string, string>;
  error: string;
};

/** `GET runs/<id>/qa/` (JSW-51): what a QA run's `qa/` folder holds, its report's text, and the run's outcome. */
export type QaEvidence = {
  run: number;
  folder: string;
  /** `name` is relative to the folder (it may hold `/`); `gif`: a recording. */
  files: { name: string; kind: "image" | "text"; size: number; gif: boolean }[];
  /** `report.md`'s text; null when it has none. */
  report: string | null;
  outcome: QaOutcome | SetupRun["outcome"];
  marker: string;
};

/** `GET qa-setting/` (JSW-51): whether this station runs QA. Its QA runs' profile is their team's `qa` role (JSW-61). */
export type QaSetting = {
  enabled: boolean;
  station: string;
  updated_by: string;
  updated: string | null;
};

/** One issue in flight, as the Active page lists it (`GET active/`, JSW-23). */
export type ActiveIssue = {
  key: string;
  summary: string;
  project: { slug: string; name: string; jira_key: string };
  status: string;
  /** JSW-96: the page its link opens. */
  kind: IssueKind;
  stack: { n: number | null; state: InstanceState } | null;
  /** Its newest instance's merge conflicts (JSW-32); null without an instance. */
  merge: MergeConflicts | null;
  /** Its latest run; JSW-47 adds what its stream last showed, quiet minutes, a limit stop and a resume's wait; `started`
   * (null while queued) and `context_levels` (not on a station's: its own aren't copied) are for its time and context. */
  latest_run:
    | ({ kind: RunKind; status: SetupRun["status"]; created: string; id?: number; outcome?: SetupRun["outcome"] } & Pick<
        SetupRun,
        "activity" | "last_line_at" | "quiet_min" | "limit" | "not_before" | "context_levels" | "over_time" | "context_limit" | "context_stop" | "cancelled_by"
      > & { started?: string | null; /** A station's run (JSW-46): its cost and end. */ cost_usd?: number | null; finished?: string | null })
    | null;
  group: "waiting" | "running" | "rest" | "quiet";
  live: IssueLive;
  waiting_on: IssueWaitingOn;
  running: boolean;
  /** As `IssueWork.read_only` (JSW-29). */
  read_only: string;
  /** A station's issue (JSW-46): its badge and the link to it there; null for this hub's own. */
  station: (StationBadge & { link: string }) | null;
};

/** `live_runs`: every run queued or running, of any kind (JSW-45: what a hub shows as this station's live runs);
 * `playgrounds`: every project's live playgrounds (JSW-122), absent from a server before it. */
export type ActiveIssues = { rows: ActiveIssue[]; live: boolean; live_runs?: number; playgrounds?: PlaygroundBrief[] };

/** A playground (JSW-122): a worktree with no issue, `playground/<name>` in every repo. */
export type PlaygroundInfo = { name: string; made: boolean };

/** A playground as /active and its project's list show it. `worktree_path` is "" until its make has made it. */
export type PlaygroundBrief = {
  id: number;
  name: string;
  branch: string;
  project: { slug: string; name: string };
  worktree_path: string;
  n: number | null;
  state: InstanceState;
  urls: Record<string, string>;
  created: string;
  last_op: InstanceOp | null;
};

/** A file as `git` names it: its status letters (`A`, `M`, `??`, …) and its path. */
export type ChangedPath = { status: string; path: string };

/** One repo's block of `repos.sh diff` (JSW-122): `repo` "." for the root, else a member's path. `changed` is null
 * when the block couldn't be read (`error`): unknown, never "no changes". */
export type RepoChanges = {
  repo: string;
  branch: string;
  base: string;
  changed: boolean | null;
  ahead: number | null;
  behind: number | null;
  commits: { sha: string; subject: string }[];
  files: ChangedPath[];
  uncommitted: ChangedPath[];
  error: string;
};

/** What a worktree changed, per repo, read now; `lost` is what a playground's Discard takes with it. */
export type InstanceChanges = { repos: RepoChanges[]; error: string; lost: string };

/** A landed base tip a worktree's branch doesn't contain: `repo` is "." for the root, else a member's path. */
export type BehindTip = { repo: string; base: string; key: string; sha: string };

/** Every step a landing records (`core/landing.py`), each labelled in `instances.landing.step`. `gate`, `review`, `check`,
 * `paused` and `resume` are only old landings', kept as they were recorded (repos.sh gate is gone since JSW-93). */
export type LandingStepName =
  | "merge" | "land" | "ci" | "again" | "comment" | "merged" | "notice" | "tip" | "conflicts"
  | "gate" | "review" | "check" | "paused" | "resume";
export type LandingStep = {
  step: LandingStepName;
  ok: boolean;
  detail: string;
  at: string;
  /** `again` only (JSW-179): when the pause it names ends and the next try begins, or began (`begun`). */
  next_at?: string;
  begun?: boolean;
};

/** Merging an approved issue's PR(s) from the app, one landing at a time per project (JSW-21). */
export type Landing = {
  id: number;
  issue_key: string;
  /** `paused` (JSW-33): it met the merge-conflict pause and waits for its resolution (`error` says why; cancellable as
   * queued); `resumed`: a new landing carried it on (`resumed_by`). */
  status: "queued" | "running" | "done" | "failed" | "cancelled" | "paused" | "resumed";
  requested_by: string;
  created: string;
  started: string | null;
  finished: string | null;
  steps: LandingStep[];
  /** The PRs it merged, by URL. */
  merged: string[];
  tips: { repo: string; slug: string; base: string; sha: string }[];
  error: string;
  /** Queued only: the issues whose landings run first. */
  after: string[];
  /** The paused landing this one carries on (JSW-33). */
  resumes: number | null;
  /** Resumed only: the landing that carries it on. */
  resumed_by: number | null;
};

export type CheckBucket = "pass" | "fail" | "pending" | "skipping" | "cancel";

/** One open PR as the merge check reads it from GitHub: its checks, sensitive paths and size. */
export type MergeCheckPr = {
  repo: string;
  slug: string;
  number: number;
  url: string;
  base: string;
  checks: { error: string; counts: Record<CheckBucket, number> | null; failing: { name: string; workflow: string; link: string; after_land?: boolean }[]; total: number | null };
  /** The workspace's own checks that only the merge can turn green (JSW-178): judged on the lander's commit, before this PR merges, last. */
  after_land?: string[];
  /** Set when GitHub couldn't be read for the PR's files and size. */
  error: string;
  additions?: number | null;
  deletions?: number | null;
  changed_files?: number | null;
  sensitive?: string[];
  files_listed?: number;
  /** False when GitHub listed fewer files than the PR changes: a sensitive one could be among the rest. */
  files_complete?: boolean;
  mergeable?: string;
  merge_state?: string;
};

/** What the merge will check before a merge (JSW-21): shown, never enforced here. */
export type MergeCheck = {
  refusal: string;
  review: SetupRun | null;
  /** The story machine's state and reason (`repos.sh next`, read now). */
  phase: string;
  reason: string;
  prs: MergeCheckPr[];
  error: string;
};

/** One row of the plugin's `stack-resources.sh check` (statuscheck's shape). */
export type ResourceCheckRow = { name: string; status: "OK" | "FAIL" | "WARN" | "INFO"; detail: string };

/** A project's instances as last read, and whether a refresh a human asked for is still waiting. */
export type Instances = {
  has_stack: boolean;
  synced_at: string | null;
  requested_at: string | null;
  refreshing: boolean;
  /** The resource check's FAIL rows: the project's stack clashes with another's, or the host (slice 5c). */
  resource_clashes: ResourceCheckRow[];
  /** The project's latest assigner run (slice 6b). */
  assigner: SetupRun | null;
  /** The issues the project's assigner runs created: each has a review screen (JSW-17). */
  reviewable: string[];
  /** The live instances, in full. */
  instances: Instance[];
  /** The wiped and gone ones (JSW-26), their own fields only: a row's record is `getInstance`'s, read when opened. */
  kept: KeptInstanceSummary[];
};

/** A kept instance as the Instances list sends it (JSW-26): `left` is what its wipe left, null when no wipe finished. */
export type KeptInstanceSummary = Pick<
  Instance,
  "id" | "kind" | "worktree_path" | "branch" | "issue_key" | "n" | "home" | "created" | "retired_at" | "retired_by"
> & { state: KeptState; left: string[] | null };

/** What a `resources.conf` claims (slice 5c): read to be shown; the plugin's check judges it. */
/** A kind of instance number (stack contract 3): ISSUE_RANGE, PLAYGROUND_RANGE, JOB_RANGE, TRIAL_RANGE. */
export type ResourceKind = "issue" | "playground" | "job" | "trial";

export type ResourceSummary = {
  name_prefix: string;
  /** The span of the ranges, lowest to highest. */
  instances: [number, number] | null;
  /** Each kind's range and the ports its instances cover (null without a port block), item 496; absent from an older app. */
  kinds?: { kind: ResourceKind; range: [number, number]; ports: [number, number] | null }[];
  block: [number, number] | null;
  ports_per_instance: number | null;
  subnet: string;
  /** The main checkout's own fixed ports (`DB_PORT`, `API_PORT`, …): shown, not checked. */
  main_ports: Record<string, number>;
};

export type ResourceCheck = { exit_code: number | null; rows?: ResourceCheckRow[]; error?: string };

export type ProjectResources = {
  slug: string;
  name: string;
  jira_key: string;
  /** The project's `stack.d/resources.conf`, "" when it has none. */
  conf: string;
  checked_at: string | null;
  summary: ResourceSummary | null;
  check: ResourceCheck | null;
  instances: { n: number; issue_key: string; state: InstanceState; ports: [number, number] | null; conflicts: InstanceConflict[] }[];
};

export type WorkspaceResources = {
  projects: ProjectResources[];
  /** Stacks on this machine the registry doesn't hold (`JSW_STACK_CONFS_EXTRA`), compared against too. */
  extra: { conf: string; summary: ResourceSummary | null; error: string }[];
};

export type Commit = { sha: string; author: string; date: string; subject: string; parents: string[]; refs: string[] };

export type StatusChange = { at: string; from_status: string; to_status: string };

export type { IssueKind };

export type Issue = {
  key: string;
  project: string;
  summary: string;
  type: string;
  status: string;
  assignee: string;
  priority: string;
  parent_key: string;
  created: string;
  updated: string;
  status_changes: StatusChange[];
  /** JSW-96: the page its links open (`issuePath`): an Epic's `/epics`, a story's `/stories`, any other `/issues`. */
  kind: IssueKind;
};

export type ToolCount = { name: string; calls: number; errors: number };

/** Claude Code's own figures (`ClaudeConversation.ASSISTANT_FIELDS`). */
export type ClaudeFields = { sidechain_turns: number | null };

/** Muse Code's own figures (`MuseConversation.ASSISTANT_FIELDS`): reasoning is part of its output. */
export type MuseFields = { tokens_reasoning: number | null; parent_session_id: string; is_subagent: boolean };

/**
 * One session's share for one skill: the figures every assistant has, and under `assistant` its
 * own. `tokens_in` is uncached input for both assistants (Muse's own count includes the cache).
 */
export type Conversation = {
  id: number;
  project: string;
  provider: "claude-code" | "muse-code";
  session_id: string;
  skill: string;
  issue_key: string;
  key_status: string;
  provenance: string;
  source_path: string;
  source_mtime: string;
  copy_path: string;
  models_used: string[] | null;
  tokens_in: number | null;
  tokens_out: number | null;
  tokens_cache_read: number | null;
  tokens_cache_write: number | null;
  skill_turns: number | null;
  tool_calls: number | null;
  tool_errors: number | null;
  tools: ToolCount[] | null;
  first_ts: string;
  last_ts: string;
  wall_clock_s: number | null;
  last_turn_tokens: number | null;
  client_version: string;
  size_bytes: number | null;
  token_total: number | null;
  assistant: ClaudeFields | MuseFields;
};

/** Where an entry came from in its session, beside its kind (`core/transcript.py`). */
type EntryMeta = { at?: string; sidechain?: boolean };

/** One entry of a transcript, a setup run's or a synced conversation's (`core/transcript.py`). A call's result is its
 *  own entry, joined to it by `id` in the viewer. */
export type TranscriptEntry = EntryMeta & (
  | { kind: "system"; text: string }
  | { kind: "user"; text: string }
  | { kind: "text"; text: string }
  | { kind: "thinking"; text: string }
  | { kind: "note"; text: string }
  | { kind: "tool"; id: string; name: string; summary: string; input?: string }
  | { kind: "tool_result"; id: string; is_error: boolean; text: string }
  | { kind: "result"; text: string; is_error: boolean; cost_usd: number | null; turns: number | null }
);

/** A synced conversation's session, as the viewer reads it (`conversations/<id>/transcript/`). */
export type ConversationTranscript = { entries: TranscriptEntry[]; total: number; truncated: boolean; provider: string; session_id: string };

export type Page<T> = { count: number; next: string | null; previous: string | null; results: T[] };

export type Trend = { days: string[]; values: number[]; total: number; change_pct: number | null };

export type Series = { id: string; label: string; values: number[] };

export type Share = { id: string; label: string; value: number; percent: number };

export type Breakdown = { shares: Share[]; slices: { id: string; label: string; value: number }[] | null; total: number };

export type Overview = {
  projects: { slug: string; name: string; key: string }[];
  totals: { projects: number; commits: number; issues: number; conversations: number | null; tokens: number | null };
  window: { from: string; to: string } | null;
  trends: { commits: Trend; issues: Trend; conversations: Trend; tokens: Trend };
  commits_by_day: { days: string[]; series: Series[]; releases: { day: string; tags: { slug: string; project_name: string; tag: string }[] }[] };
  tokens_by_day: { days: string[]; series: Series[] };
  issues_by_project: Breakdown;
  issues_by_status: Breakdown;
};

/** A picture sent with a chat's message (backlog 917): `url` serves it (a path on the API's origin); `missing`: its
 * bytes aren't on this machine (an instance's copy of the chat). */
export type ChatFile = { id: number; name: string; type: string; size: number; url: string; missing: boolean };

/** A playground chat's turn (JSW-124): its run (kind `playground`), with the chat it is in, the message it was sent, the
 * pictures sent with it (absent from a server before them) and its reply (the turn's final text, "" until it ends). */
export type ChatTurn = SetupRun & { chat: number; message: string; files?: ChatFile[]; reply: string };

/** What a chat runs on: its worker profile (null: a built-in default), and the model and effort that was then ("" = the
 * CLI's default). */
export type ChatModel = Pick<SetupRun, "profile" | "model" | "effort">;

/** One of a playground's chats (backlog 930), without its turns; null = not measured. The model is its latest turn's. */
export type ChatSummary = ChatModel & {
  /** What its subagents are fixed to; null = the same as the chat. */
  subagents?: ChatModel | null;
  /** Its first turn's id. */
  id: number;
  /** The session its next message resumes; null when claude made none, and `resumable` is false: a message starts a new chat. */
  session_id: string | null;
  resumable: boolean;
  turns: number;
  started: string;
  last: string;
  /** Its first message on one line, in plain words, cut; "" when it was only pictures (`files` counts them). */
  first_message: string;
  files: number;
  cost_usd: number | null;
  context: number | null;
  window: number | null;
  /** How many tokens its conversation may hold before it is told to stop. */
  limit?: number | null;
  /** Its turn under way. */
  live: number | null;
  /** How it stands: at work, asking the person something, stopped on the usage limit (its resume waiting for the reset
   * too); "" for none of these. */
  state: "" | "working" | "waiting" | "limit";
};

/** The session a playground chat's next message resumes (backlog 688). */
export type ChatResume = { session_id: string; turn: number; turns: number; context: number | null; window: number | null; limit?: number | null; state?: SessionRoom["state"] };

/** A playground's chat (JSW-124, `GET playgrounds/<id>/chat/?chat=…`): one chat's turns, oldest first, with their `count`
 * and the session they share; and of the playground, every chat's line, what a new one runs on, the turn under way in
 * any of them, and why no message can be sent now ("" = one can). Kept, read only, after Convert to issue. */
export type PlaygroundChat = {
  playground: {
    id: number;
    kind: "issue" | "playground" | "job";
    name: string;
    branch: string;
    issue_key: string;
    state: InstanceState;
    urls: Record<string, string>;
    worktree_path: string;
    project: { slug: string; name: string };
  };
  /** The chat the turns are of; null when there is none yet. */
  chat: number | null;
  /** The session the next message resumes: the last one claude made; null = the next message starts one. */
  session_id: string | null;
  /** That session (backlog 688): its turns, and its last turn's context and the model's window (null = unmeasured); null
   * when the next message starts one. */
  resume?: ChatResume | null;
  turns: ChatTurn[];
  count: number;
  /** Every chat, the one with the newest turn first. */
  chats: ChatSummary[];
  default_profile: ChatModel;
  live: number | null;
  /** Another run holding its worktree (a Convert to issue's id, JSW-123), beside which no turn is taken; else null. */
  held_by: number | null;
  refusal: string;
  /** The refusal is a linked subagent at work, alone: a message sent `anyway` goes beside it. */
  can_go_on?: boolean;
};

/** How a subagent stands: `limit`, stopped by the plan's usage limit; `stopped` by its caller or the person; `lost` when it gave no sign of life for too long, as one
 * whose session died. */
export type SubagentState = "working" | "finished" | "limit" | "failed" | "stopped" | "lost";

/** A subagent (Claude Code's Agent tool), as its files say (`core/subagents.py`); null or "" = unknown. */
/** Tokens over all of a subagent's requests, by what they cost; cache reads are most of them, and cost least. */
export type SubagentTokens = { input: number; cache_read: number; cache_write: number; output: number; total: number };

export type Subagent = {
  id: string;
  /** The session that started it: with the id, what names it. */
  session: string;
  /** The subagent that started it, "" when the session itself did. */
  parent: string;
  description: string;
  type: string;
  /** What it really ran on. */
  model: string;
  effort: string;
  started: string | null;
  /** Null while it works. */
  ended: string | null;
  /** Of that time, how long it had ended before a message woke it. */
  idle_s: number;
  /** How full its conversation is, now or at its end: its last request's size, out of its model's window. */
  context: number | null;
  window: number | null;
  tokens: SubagentTokens | null;
  cost_usd: number | null;
  state: SubagentState;
  /** Why it failed, or the usage limit's own words. */
  error: string;
  /** It works again after it had stopped or failed. */
  resumed?: boolean;
  /** What it is doing now: the tool, and on what (its description, or a file's name). */
  doing: { tool: string; what: string } | null;
  /** Its transcript is still there to open. */
  transcript: boolean;
};

/** The subagents one message led to, oldest first. */
export type SubagentBatch = { id: string; at: string | null; text: string; /** A chat's: the turn it was. */ run: number | null; agents: Subagent[] };

/** Who started subagents: a chat of the playground (`number`: by age) or a lead conversation (`label`). A chat's cost,
 * `chat_cost_usd`, has its subagents' in it already; a lead's are added to the playground's. */
export type SubagentCaller = {
  kind: "chat" | "lead";
  id: string;
  label: string;
  number: number | null;
  agents: number;
  /** What is known, added up; `unknown`: of how many it isn't. */
  cost_usd: number | null;
  unknown: number;
  chat_cost_usd: number | null;
  /** The caller's own conversation, never its subagents' added up. */
  context: number | null;
  window: number | null;
  /** A chat's: how many tokens it may hold before it is told to stop. */
  limit?: number | null;
  /** Its subagents', added up where known; `tokens_unknown`: of how many they aren't. */
  tokens: SubagentTokens | null;
  tokens_unknown: number;
  batches: SubagentBatch[];
};

/** A lead's subagent that edited files here and that nobody linked: offered, never counted. */
export type UnlinkedSubagent = Subagent & {
  lead: { label: string; session: string };
  /** The other playground that counts it now, through a linked one above it: linking it moves it here. */
  playground?: { id: number; name: string; project: string } | null;
};

/** A playground's subagents (`GET playgrounds/<id>/agents/`, `core/playground_agents.py`). */
export type PlaygroundAgents = {
  callers: SubagentCaller[];
  unlinked: UnlinkedSubagent[];
  agents: number;
  chats: number;
  /** Its chats' turns and its conversions. */
  runs: number;
  /** The chats' turn under way, which may start more. */
  live: number | null;
  working: number;
  /** The linked ones at work: a message, Convert and Discard wait for them, or go on `anyway`. */
  holding: { id: string; description: string; lead: string }[];
  refusal: string;
  /** The playground's, each dollar once: its chats', and the linked subagents'. */
  cost: { cost_usd: number | null; unknown: number };
  /** The contexts' shares (percent) worth a warning. */
  context_levels: { warn: number; high: number };
};

/** One of them with its conversation from byte `after` on; `offset`: what to ask after next. */
export type SubagentConversation = { agent: Subagent | UnlinkedSubagent; entries: TranscriptEntry[]; offset: number };
