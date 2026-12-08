/**
 * A story (JSW-73, `backend/server/core/stories.py`): a Jira Story whose features are its sub-tasks, ordered by
 * "depends on" (Jira's Blocks links). Its states are the plugin's (`repos.sh plan`), read in the background and kept;
 * reading the page never runs the plugin. Editing an edge is the user's (or the lead's); Start and Read again a run's;
 * landing the story is `POST issues/<KEY>/merge/` (the user's button, an agent's only under its grant).
 */
import { apiRequest } from "./client";
import type { Landing } from "./types";

export type FeatureState = "blocked" | "ready" | "in-progress" | "in-review" | "approved" | "merged" | "unknown";
export type StoryState = "collecting" | "qa" | "landing" | "merged" | "unknown";

export type StoryAction = {
  id: number;
  kind: "read" | "start" | "cut";
  target: string;
  status: "queued" | "running" | "done" | "failed";
  requested_by: string;
  created: string;
  started: string | null;
  finished: string | null;
  steps: { step: string; ok: boolean; detail: string; at: string }[];
  error: string;
  /** A start's executor run, a cut's QA run. */
  run: number | null;
};

export type StoryRun = { id: number; kind: string; status: string; outcome: string; marker: string; created: string; finished: string | null };

export type StoryInstance = { id: number; worktree_path: string; branch: string; state: string; n: number | null };

export type StoryFeature = {
  key: string;
  summary: string;
  /** Jira's status. */
  status: string;
  /** The features it depends on (the read model's Blocks links). */
  depends_on: string[];
  /** The plan's word for it, "" before a plan was read. */
  state: FeatureState | "";
  reason: string;
  instance: StoryInstance | null;
  run: StoryRun | null;
  landing: Landing | null;
  /** A start of it, queued or running. */
  starting: StoryAction | null;
};

export type Story = {
  key: string;
  summary: string;
  status: string;
  project: string;
  branch: string;
  state: StoryState | "";
  reason: string;
  read_at: string | null;
  plan_error: string;
  plan_exit: number | null;
  features: StoryFeature[];
  edges: { from: string; to: string }[];
  /** The story's own worktree (once every feature merged). */
  instance: StoryInstance | null;
  landing: Landing | null;
  /** Why "Land into development" can't queue now ("" when it can). */
  land_refusal: string;
  qa_plans: { feature: string; plan: string }[];
  /** JSW-115: the features with no QA plan in the story's worktree, which its QA doesn't test, and why; `owed`: the
   *  executor said `QA: owed` (it holds the story under "QA required"). */
  qa_untested: { feature: string; why: string; owed: boolean }[];
  /** `auto`: the project's (or the story's) start-features grant starts ready features; `button`: the user's Start. */
  start_policy: "auto" | "button";
  reading: StoryAction | null;
  cutting: StoryAction | null;
  actions: StoryAction[];
  /** The backlog request it was planned from, its text the why beside the what. */
  request: { id: number; title: string; status: string; project: string; text: string } | null;
};

const post = (body: unknown = {}): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const base = (key: string) => `/stories/${encodeURIComponent(key)}/`;

export const START_SCOPE = "start-features";

export const getStory = (key: string) => apiRequest<Story>(base(key));

/** Read the plan again (a step the app runs). */
export const readStory = (key: string) => apiRequest<StoryAction>(`${base(key)}read/`, post());

/** `feature` depends on `dependsOn` (added), or no longer (removed): written to Jira. 409 says why not. */
export const editStoryEdge = (key: string, feature: string, dependsOn: string, op: "add" | "remove") =>
  apiRequest<{ story: Story }>(`${base(key)}edges/`, post({ feature, depends_on: dependsOn, op }));

/** Start a ready feature: its branch and worktree, its executor run. */
export const startFeature = (key: string, feature: string) =>
  apiRequest<StoryAction>(`${base(key)}features/${encodeURIComponent(feature)}/start/`, post());

/** The story's own worktree, when the plan reads qa (the plan's read queues it too). */
export const cutStory = (key: string) => apiRequest<StoryAction>(`${base(key)}cut/`, post());

/** Land into development: the story instance's landing. */
export const landStory = (key: string) => apiRequest<Landing>(`/issues/${encodeURIComponent(key)}/merge/`, post());
