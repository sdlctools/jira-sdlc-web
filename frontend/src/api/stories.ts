/**
 * A story (JSW-73, `backend/server/core/stories.py`): a Jira Story whose features are its sub-tasks, ordered by
 * "depends on" (Jira's Blocks links). Its states and next actions are the plugin's story machine's (`repos.sh story`,
 * JSW-92), read in the background and kept; reading the page never runs the plugin. Editing an edge is the user's (or the lead's); Start and Read again a run's;
 * landing the story is `POST issues/<KEY>/merge/` (the user's button, an agent's only under its grant).
 */
import { apiRequest } from "./client";
import type { Landing } from "./types";

/** Layer 1 (a branch), and a feature's `blocked` (the machine's contract, repos-next.txt). */
export type FeatureState =
  | "blocked" | "ready" | "in-progress" | "in-review" | "approved" | "merging" | "landing" | "merged" | "conflict"
  | "stopped" | "unknown";
/** Layer 2 until the story's QA gate is passed, then its own branch's layer-1 state (repos-story.txt). */
export type StoryState = "planned" | "collecting" | "refresh" | "qa" | "failed" | FeatureState;
/** The machine's next action, and who takes it. */
export type MachineAction =
  | "cut" | "execute" | "review" | "merge" | "land" | "resolve" | "refresh" | "qa" | "confirm-fixes" | "decide"
  | "retry" | "-" | "";
export type MachineWho = "script" | "model" | "user" | "-" | "";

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
  /** The machine's word for it, "" before the story was read. */
  state: FeatureState | "";
  reason: string;
  /** feature, refresh (a refresh feature) or fixes (a QA round's fixes feature). */
  kind: "feature" | "refresh" | "fixes" | "";
  action: MachineAction;
  who: MachineWho;
  /** Why it stopped ("-" when it didn't). */
  code: string;
  /** What it waits for. */
  by: string[];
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
  /** The machine's next action for the story, and who takes it (JSW-92). */
  action: MachineAction;
  who: MachineWho;
  code: string;
  /** The project's QA setting as the machine read it (JST_QA), its round and the round limit. */
  qa: "off" | "reported" | "required" | "";
  round: number;
  rounds: number;
  /** The features it waits on that no rule will move, and why. */
  waiting: { key: string; reason: string }[];
  /** Its open findings: the comment's id and its first line. */
  findings: { id: string; first: string }[];
  /** The machine asks for the story's own worktree: its QA is due, or it is past its QA gate. */
  worktree_due: boolean;
  /** The waiting reasons, joined ("" when none). */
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
  /** JSW-92: the QA round's plans as the machine reads them (`feature` a key or `findings`; `plan` the file, "" for
   *  findings), each with the result its run recorded on the story's heads ("" while none has). */
  qa_plans: { feature: string; plan: string; result: string }[];
  /** JSW-92: the jsw/qa result on the story's heads: passed, failed, incomplete, invalid, or "" when none. */
  qa_result: string;
  /** JSW-115: the features with no QA plan in the story's round, which its QA doesn't test, and why; `owed`: the
   *  executor said `QA: owed` (it holds the story under "QA required"). */
  qa_untested: { feature: string; why: string; owed: boolean }[];
  /** JSW-92: the story and features the machine says are ready for Done (merged; Done stays the user's to set). */
  notices: string[];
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
