/**
 * Jobs (JSW-62, `backend/server/core/jobs.py` and `job_views.py`): a project's job, a skill run by a manager in steps
 * and its agents, all app runs. Shapes as the server's (`jobs.payload`, `jobs.detail`).
 */
import { apiRequest } from "./client";
import type { SetupRun } from "./setup";
import type { TeamRef } from "./teams";

export const JOB_DRIVES = ["fresh", "continue", "terminal"] as const;
export type JobDrive = (typeof JOB_DRIVES)[number];
export type JobState = "planning" | "plan_ready" | "running" | "reporting" | "done" | "stopped" | "cancelled";
export const LIVE_JOB_STATES: readonly JobState[] = ["planning", "plan_ready", "running", "reporting"];
/** An agent's seat: any team role but the manager's. */
export const AGENT_ROLES = ["reviewer", "executor", "assigner", "qa"] as const;
export type AgentRole = (typeof AGENT_ROLES)[number];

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
  skill: string;
  args: string;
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
  /** Its runs' own costs added up; null when none was measured. */
  cost_usd: number | null;
  seconds: number | null;
  stop_reason: string;
  /** A node waits for the usage limit's reset. */
  paused: { window: string; resumes_at: string } | null;
  report: string | null;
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
  can_take_over: boolean;
};

export type NewJob = { skill: string; args: string; title: string; drive: Exclude<JobDrive, "terminal">; team: number | null };

const send = (body: unknown = {}): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const listJobs = (slug: string) => apiRequest<{ jobs: Job[] }>(`/projects/${encodeURIComponent(slug)}/jobs/`);

export const startJob = (slug: string, job: NewJob) =>
  apiRequest<JobDetail>(`/projects/${encodeURIComponent(slug)}/jobs/`, send({ ...job, team: job.team ?? undefined }));

export const getJob = (id: number) => apiRequest<JobDetail>(`/jobs/${id}/`);

/** The plan card's Run: the plan as run is the proposed one with these edits. */
export const runPlan = (id: number, edits: PlanEdit[]) => apiRequest<JobDetail>(`/jobs/${id}/plan/run/`, send({ edits }));

/** Revise with a note: the manager's plan step again. */
export const revisePlan = (id: number, note: string) => apiRequest<JobDetail>(`/jobs/${id}/plan/revise/`, send({ note }));

export const cancelJob = (id: number) => apiRequest<JobDetail>(`/jobs/${id}/cancel/`, send());
export const retryJob = (id: number) => apiRequest<JobDetail>(`/jobs/${id}/retry/`, send());
export const takeOverJob = (id: number) => apiRequest<JobDetail>(`/jobs/${id}/take-over/`, send());

/** Every project's jobs in these states (the Waiting list's plan cards: `plan_ready`). */
export const listJobsIn = (states: JobState[]) =>
  apiRequest<{ jobs: (Job & { project_name: string })[] }>(`/jobs/?state=${states.join(",")}`);
