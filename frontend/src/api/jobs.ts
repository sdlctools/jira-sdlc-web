/**
 * Jobs (JSW-62, `backend/server/core/jobs.py` and `job_views.py`): a project's job, a skill run by a manager in steps
 * and its agents, all app runs. JSW-63: a job starts from a **kind** (a skill added on purpose, its card's defaults;
 * `core/job_kinds.py`) or a **prompt** (its instruction kept with the job). Shapes as the server's (`jobs.payload`,
 * `jobs.detail`, `job_kinds.payload`).
 */
import type { EpicRef } from "./epics";
import { apiRequest } from "./client";
import type { SetupRun } from "./setup";
import type { TeamRef, TeamRole } from "./teams";

export const JOB_DRIVES = ["fresh", "continue", "terminal"] as const;
export type JobDrive = (typeof JOB_DRIVES)[number];
export type JobState = "planning" | "plan_ready" | "running" | "reporting" | "done" | "stopped" | "cancelled";
/** An agent's seat: any team role but the manager's. */
export const AGENT_ROLES = ["reviewer", "executor", "assigner", "qa"] as const;
export type AgentRole = (typeof AGENT_ROLES)[number];
/** Where a job runs (JSW-101, D1), chosen at its start: the project's main checkout (notes only), a dedicated worktree
 * made at its start, or that worktree with its own instance of the project's stack. */
export const JOB_ENVIRONMENTS = ["main", "worktree", "instance"] as const;
export type JobEnvironmentKind = (typeof JOB_ENVIRONMENTS)[number];
/** The extended permission boxes, offered only in a dedicated environment: a read-only shell, the web, writing. */
export const JOB_TOOLS = ["shell", "web", "write"] as const;
export type JobTool = (typeof JOB_TOOLS)[number];
export type JobEnvironmentState = "main" | "making" | "ready" | "failed" | "released" | "wiped" | "gone";
/** The environment's latest operation (make, start, stop, teardown, wipe). */
export type JobEnvironmentOp = {
  id: number;
  action: "make" | "start" | "stop" | "teardown" | "wipe";
  status: "queued" | "running" | "done" | "failed";
  requested_by: string;
  prior_state: string;
  created: string;
  started: string | null;
  finished: string | null;
  exit_code: number | null;
  failed_step: string;
  error: string;
  urls: Record<string, string>;
  left: unknown;
  has_log: boolean;
};
/** A job's environment as its payload gives it: released when the job ends (an instance stopped, the worktree kept),
 * wiped by the user from the job's page. */
export type JobEnvironment = {
  kind: JobEnvironmentKind;
  tools: string[];
  path: string | null;
  branch: string | null;
  state: JobEnvironmentState;
  error: string;
  instance: { id: number; n: number | null; state: string; urls: Record<string, string> } | null;
  op: JobEnvironmentOp | null;
  can_wipe: boolean;
};

/** A node of the plan: its brief is all its agent sees. `merged` / `added` say how the user's edits made it. */
export type PlanNode = {
  id: string;
  title: string;
  size: number | string | null;
  brief: string;
  role: AgentRole;
  merged?: string[];
  added?: boolean;
};

/** One of the plan card's edits, in order. */
export type PlanEdit =
  | { op: "drop"; node: string }
  | { op: "merge"; nodes: string[]; title?: string }
  | { op: "add"; title: string; brief: string; role?: AgentRole; size?: number | string | null }
  | { op: "edit"; node: string; title?: string; brief?: string; role?: AgentRole; size?: number | string | null };

/** A node as the job page shows it: the plan's node, with its agent runs, cost and time. */
export type NodeRuns = PlanNode & { runs: number[]; run: number | null; status: SetupRun["status"] | ""; outcome: string; cost_usd: number | null; seconds: number | null };

/** A node's run, a manager's step's or an agent's, as `runs/<id>/` gives it, with its part in the job. */
export type JobRun = SetupRun & { job_node: string; role: string; lost_resume: boolean };

export type Job = {
  id: number;
  project: string;
  title: string;
  /** What it runs: a skill's name as invoked, a skill folder's path its manager follows, or "" for a prompt job. */
  skill: string;
  args: string;
  type: "skill" | "prompt";
  /** The kind it was started from; null for a prompt job, or once that kind was removed. */
  kind: { id: number; name: string; title: string } | null;
  manager_seat: string;
  agent_role: AgentRole;
  drive: JobDrive;
  state: JobState;
  team: TeamRef | null;
  by: string;
  /** A terminal job's driving session's label. */
  driver: string | null;
  session_id: string;
  created: string;
  updated: string;
  finished: string | null;
  nodes: number;
  runs: number;
  live_runs: number;
  /** The plan's agents, each node by its latest agent run. */
  agents: { total: number; live: number; done: number };
  /** Its runs' own costs added up; null when none was measured. */
  cost_usd: number | null;
  seconds: number | null;
  stop_reason: string;
  /** A node waits for the usage limit's reset. */
  paused: { window: string; resumes_at: string } | null;
  report: string | null;
  /** The epic it is on (JSW-76), or null. */
  epic: EpicRef | null;
  environment: JobEnvironment;
};

export type JobDetail = Job & {
  plan_proposed: PlanNode[];
  plan: PlanNode[];
  plan_edits: (PlanEdit & { by: string; at: string; into?: string })[];
  plan_notes: { note: string; by: string; at: string }[];
  plan_run_by: string;
  plan_run_at: string | null;
  node_runs: NodeRuns[];
  steps: { step: string; run: number; status: SetupRun["status"]; outcome: string }[];
  run_details: JobRun[];
  report_path: string;
  report_at: string | null;
  report_text: string | null;
  stopped_from: string;
  stop_run: number | null;
  error: string;
  cwd: string;
  notes_dir: string;
  /** A prompt job's instruction; "" for a skill's. */
  prompt: string;
  can_take_over: boolean;
};

/** A job the app drives, from a kind (its id: what the form left as the kind's default is sent as it shows) or a
 * prompt. Its environment always as the form shows it; the extended tools only with a dedicated one. */
type NewJobCommon = { title: string; drive: AppDrive; team: number | null; environment: JobEnvironmentKind; tools?: JobTool[] };
export type NewJob = ({ kind: number; args: string } | { prompt: string }) & NewJobCommon;
export type AppDrive = Exclude<JobDrive, "terminal">;

const send = (body: unknown = {}): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const listJobs = (slug: string) => apiRequest<{ jobs: Job[] }>(`/projects/${encodeURIComponent(slug)}/jobs/`);

export const startJob = (slug: string, job: NewJob) =>
  apiRequest<JobDetail>(`/projects/${encodeURIComponent(slug)}/jobs/`, send(job));

export const getJob = (id: number) => apiRequest<JobDetail>(`/jobs/${id}/`);

/** The plan card's Run: the plan as run is the proposed one with these edits. */
export const runPlan = (id: number, edits: PlanEdit[]) => apiRequest<JobDetail>(`/jobs/${id}/plan/run/`, send({ edits }));

/** Revise with a note: the manager's plan step again. */
export const revisePlan = (id: number, note: string) => apiRequest<JobDetail>(`/jobs/${id}/plan/revise/`, send({ note }));

export const cancelJob = (id: number) => apiRequest<JobDetail>(`/jobs/${id}/cancel/`, send());
export const retryJob = (id: number) => apiRequest<JobDetail>(`/jobs/${id}/retry/`, send());
export const takeOverJob = (id: number) => apiRequest<JobDetail>(`/jobs/${id}/take-over/`, send());
/** Resume now on a job paused on the usage limit (JSW-65): its held nodes go now, the user's word that the window is open. */
export const resumeJob = (id: number) => apiRequest<JobDetail>(`/jobs/${id}/resume/`, send({ now: true }));
/** Wipe an ended job's environment (JSW-101): its worktree and branch `job/<id>` removed, its instance torn down. */
export const wipeJobEnvironment = (id: number) => apiRequest<JobDetail>(`/jobs/${id}/environment/wipe/`, send());

/** A job as every project's list gives it. */
export type ProjectJob = Job & { project_name: string };

/** Every project's jobs in these states (the Waiting list's plan cards: `plan_ready`; Active's live ones); none named:
 * every job (the Jobs section), newest first. */
export const listJobsIn = (states: JobState[]) =>
  apiRequest<{ jobs: ProjectJob[] }>(states.length === 0 ? "/jobs/" : `/jobs/?state=${states.join(",")}`);

// --- the kinds (JSW-63) -----------------------------------------------------------------------------------------------

/** One skill's check, read now: where it was found, its frontmatter, whether it declares the jsw job contract, and how
 * its run invokes it (`""`: its manager follows its SKILL.md). */
export type SkillCheck = {
  skill: string;
  found: boolean;
  where: string;
  path: string | null;
  looked: string[];
  name: string;
  description: string;
  contract: boolean;
  invoke: string;
  problems: string[];
};

export type JobKind = {
  id: number;
  name: string;
  title: string;
  purpose: string;
  /** The skill's reference: a name as invoked, `plugin:skill`, or a folder's path. */
  skill: string;
  manager_seat: TeamRole;
  agent_role: AgentRole;
  defaults: { team: TeamRef | null; drive: AppDrive; args: string; environment: JobEnvironmentKind };
  by: string;
  created: string;
  updated: string;
  /** How many jobs were started from it. */
  jobs: number;
  check: SkillCheck;
};

export type JobKinds = {
  kinds: JobKind[];
  seats: TeamRole[];
  agent_roles: AgentRole[];
  drives: AppDrive[];
  environments: JobEnvironmentKind[];
  tools: JobTool[];
  /** The frontmatter declaration of the jsw job contract: `metadata: {<key>: "<version>"}`. */
  contract: { key: string; version: string };
};

/** A kind's card as a write sends it: on an edit, the fields named only. */
export type KindFields = {
  skill?: string;
  name?: string;
  title?: string;
  purpose?: string;
  manager_seat?: TeamRole;
  agent_role?: AgentRole;
  team?: number | null;
  drive?: AppDrive;
  args?: string;
  environment?: JobEnvironmentKind;
};

export const listKinds = () => apiRequest<JobKinds>("/jobs/kinds/");
export const addKind = (fields: KindFields) => apiRequest<JobKind>("/jobs/kinds/", send(fields));
export const editKind = (id: number, fields: KindFields) =>
  apiRequest<JobKind>(`/jobs/kinds/${id}/`, { ...send(fields), method: "PATCH" });
export const removeKind = (id: number) => apiRequest<void>(`/jobs/kinds/${id}/`, { method: "DELETE" });
/** One reference checked, nothing written (Add kind's preview). */
export const checkSkill = (skill: string) => apiRequest<SkillCheck>("/jobs/kinds/check/", send({ skill }));
