/** The read API: projects, issues, commits, conversations, instances and the overview. Screens call these, never `fetch`. */
import { apiRequest } from "./client";
import type {
  ActiveIssues,
  Commit,
  Conversation,
  ConversationTranscript,
  InstanceAction,
  Instance,
  InstanceChanges,
  InstanceMachine,
  InstanceOp,
  InstanceOpLog,
  Instances,
  Issue,
  IssueWork,
  Landing,
  MergeCheck,
  MergeConflicts,
  MergeFile,
  MergeScreen,
  Overview,
  Page,
  PlaygroundAgents,
  PlaygroundChat,
  Subagent,
  SubagentConversation,
  ChatTurn,
  Project,
  WorkspaceResources,
  Worktree,
} from "./types";

const query = (params: Record<string, string | number | boolean | undefined>) => {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "" && value !== false) search.set(key, String(value === true ? 1 : value));
  }
  const text = search.toString();
  return text === "" ? "" : `?${text}`;
};

export const getOverview = () => apiRequest<Overview>("/overview/");

export const listProjects = () => apiRequest<Project[]>("/projects/");

export const getProject = (slug: string) => apiRequest<Project>(`/projects/${encodeURIComponent(slug)}/`);

export const listWorktrees = (slug: string) => apiRequest<Worktree[]>(`/projects/${encodeURIComponent(slug)}/worktrees/`);

/** The issue worktrees' instances as last read (slice 5a). */
export const getInstances = (slug: string) => apiRequest<Instances>(`/projects/${encodeURIComponent(slug)}/instances/`);

/** One instance in full: a kept row's record (its ops, runs and landing) when its row is opened (JSW-26). */
export const getInstance = (slug: string, instanceId: number) =>
  apiRequest<Instance>(`/projects/${encodeURIComponent(slug)}/instances/${instanceId}/`);

/** Start, stop, tear down or wipe an instance (staff, slice 5b): the queued op, or a 409 saying why not now. A
 * playground's wipe (its Discard, JSW-122) is refused unless `confirm` is true. */
export const requestInstanceOp = (slug: string, instanceId: number, action: InstanceAction, confirm?: boolean, anyway?: boolean) =>
  apiRequest<InstanceOp>(`/projects/${encodeURIComponent(slug)}/instances/${instanceId}/ops/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, ...(confirm === undefined ? {} : { confirm }), ...(anyway ? { anyway } : {}) }),
  });

/** New playground (staff, JSW-122): its row, its make queued (`repos.sh playground <name>`, then `./stack start`); a
 * 409 says why not (a bad name, one in use). */
export const newPlayground = (slug: string, name: string) =>
  apiRequest<Instance>(`/projects/${encodeURIComponent(slug)}/playgrounds/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });

/** What an instance's worktree changed, per repo (`repos.sh diff`, read now; JSW-122). */
export const getInstanceChanges = (slug: string, instanceId: number) =>
  apiRequest<InstanceChanges>(`/projects/${encodeURIComponent(slug)}/instances/${instanceId}/changes/`);

/** One of a playground's chats (JSW-124, backlog 930), by its id or the latest: its turns, oldest first, every chat's
 * line, and why no message can be sent now. */
export const getPlaygroundChat = (instanceId: number, chat: number | "latest") =>
  apiRequest<PlaygroundChat>(`/playgrounds/${instanceId}/chat/?chat=${chat}`);

/** Every turn of a playground's chats, oldest first (the last 200; `count`: how many there are). */
export const getPlaygroundTurns = (instanceId: number) => apiRequest<PlaygroundChat>(`/playgrounds/${instanceId}/chat/`);

/** A playground's subagents: its chats' and the leads' linked ones, by who started them and by message. */
export const getPlaygroundAgents = (instanceId: number) => apiRequest<PlaygroundAgents>(`/playgrounds/${instanceId}/agents/`);

/** One of them, with its conversation from byte `after` on. */
export const getPlaygroundAgent = (instanceId: number, agent: string, session: string, after = 0) =>
  apiRequest<SubagentConversation>(`/playgrounds/${instanceId}/agents/${encodeURIComponent(agent)}/?session=${encodeURIComponent(session)}&after=${after}`);

/** Link a lead's subagent to the playground (the run scope); a 409 says why not. */
export const linkPlaygroundAgent = (instanceId: number, agent: string, session: string) =>
  apiRequest<{ linked: boolean; playground: number; agent: Subagent }>(`/playgrounds/${instanceId}/agents/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ agent, session }),
  });

/** Where a message goes, and with what: on with `chat`, or in a new one (`fresh`); on the worker profile `profile` from
 * here on (absent: the chat's own, or the default), its subagents on `subagents` (`"same"`: as the chat); with `images`; `anyway`: beside a linked subagent at work;
 * `little_room`: in a chat with little room left, as the page said. */
export type SayOptions = { chat?: number; fresh?: boolean; profile?: number; subagents?: number | "same"; images?: readonly File[]; anyway?: boolean; little_room?: boolean };

/** Send a playground's chat a message (the run scope, JSW-124): the next turn, queued in its worktree; a 409 says why
 * not now (a turn under way, a converted or discarded playground). Pictures (backlog 917) go in the same request, as a
 * form: all or nothing. */
export const sayToPlayground = (instanceId: number, message: string, { images = [], ...where }: SayOptions = {}) => {
  const path = `/playgrounds/${instanceId}/chat/`;
  if (images.length === 0) {
    return apiRequest<ChatTurn>(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, ...where }),
    });
  }
  const form = new FormData();
  form.set("message", message);
  for (const [name, value] of Object.entries(where)) if (value !== undefined) form.set(name, String(value));
  for (const image of images) form.append("images", image);
  return apiRequest<ChatTurn>(path, { method: "POST", body: form });  // the browser writes the form's Content-Type
};

/** An op's log as the server keeps it (scrubbed; its last 64 KiB). */
export const getInstanceOpLog = (slug: string, instanceId: number, opId: number) =>
  apiRequest<InstanceOpLog>(`/projects/${encodeURIComponent(slug)}/instances/${instanceId}/ops/${opId}/log/`);

/** What a merge would be checked against (JSW-21), read live from GitHub: verdict, checks, sensitive paths, size. */
export const getMergeCheck = (slug: string, instanceId: number) =>
  apiRequest<MergeCheck>(`/projects/${encodeURIComponent(slug)}/instances/${instanceId}/merge-check/`);

/** The merge-conflict card's Refresh (staff, JSW-32): `repos.sh conflicts` and the story machine (`repos.sh next`),
 * read again for the worktree; `machine` its answer as kept (null when never read). */
export const refreshConflicts = (slug: string, instanceId: number) =>
  apiRequest<{ merge: MergeConflicts; machine: InstanceMachine | null }>(
    `/projects/${encodeURIComponent(slug)}/instances/${instanceId}/conflicts/refresh/`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" },
  );

/** The merge-conflict card's question (staff, JSW-33): `agent` lets the agent resolve the pause (`forIssue`: and for the
 * rest of this issue, which sets its grant), `review` reviews a resolution that wasn't approved again. 409 says why not. */
export const requestResolution = (slug: string, instanceId: number, body: { action: "agent"; for_issue?: boolean } | { action: "review" }) =>
  apiRequest<{ merge: MergeConflicts }>(`/projects/${encodeURIComponent(slug)}/instances/${instanceId}/resolution/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

/** The three-way merge screen (JSW-34): its state; anyone reads it. */
export const getMergeScreen = (slug: string, instanceId: number) =>
  apiRequest<MergeScreen>(`/projects/${encodeURIComponent(slug)}/instances/${instanceId}/merge-screen/`);

/** The screen's actions (staff): `open` starts the merge in the worktree (or carries on the open one), `again` merges
 * the base once more after a push the machine still read as conflict, `save` commits and pushes, `abandon` aborts it.
 * 409 says why not (`state` with it). */
export const mergeScreenAction = (slug: string, instanceId: number, action: "open" | "again" | "save" | "abandon") =>
  apiRequest<MergeScreen>(`/projects/${encodeURIComponent(slug)}/instances/${instanceId}/merge-screen/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action }),
  });

/** One conflicted file of the screen's merge: its stages and the result. */
export const getMergeFile = (slug: string, instanceId: number, repo: string, path: string) =>
  apiRequest<MergeFile>(
    `/projects/${encodeURIComponent(slug)}/instances/${instanceId}/merge-screen/file/?${new URLSearchParams({ repo, path })}`,
  );

/** The user's result for one file (staff): written to the worktree and staged. 409 while a conflict marker is left. */
export const saveMergeFile = (slug: string, instanceId: number, repo: string, path: string, text: string) =>
  apiRequest<MergeScreen>(`/projects/${encodeURIComponent(slug)}/instances/${instanceId}/merge-screen/file/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ repo, path, text }),
  });

/** Merge (staff): queue the issue's landing; the project's landings run one at a time, in order. */
export const requestLanding = (slug: string, instanceId: number) =>
  apiRequest<Landing>(`/projects/${encodeURIComponent(slug)}/instances/${instanceId}/landings/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });

/** Cancel a landing still queued (staff). */
export const cancelLanding = (slug: string, landingId: number) =>
  apiRequest<Landing>(`/projects/${encodeURIComponent(slug)}/landings/${landingId}/cancel/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });

/** Read them again now (staff): the server syncs git, then each instance, in Dagster. */
export const refreshInstances = (slug: string) =>
  apiRequest<Instances>(`/projects/${encodeURIComponent(slug)}/instances/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });

export type IssueFilter = { project?: string; status?: string; hideDone?: boolean; limit?: number; offset?: number };

export const listIssues = ({ project, status, hideDone, limit = 2000, offset }: IssueFilter = {}) =>
  apiRequest<Page<Issue>>(`/issues/${query({ project, status, hide_done: hideDone, limit, offset })}`);

/** An issue's work in one read (JSW-23); `instance` picks the instance its Stack and Landing tabs show. */
export const getIssueWork = (key: string, instance?: number) =>
  apiRequest<IssueWork>(`/issues/${encodeURIComponent(key)}/work/${query({ instance })}`);

/** Every project's issues in flight, grouped: waiting on you, running, the rest (JSW-23). */
export const getActiveIssues = () => apiRequest<ActiveIssues>("/active/");

export const listCommits = (project: string, limit = 5000) =>
  apiRequest<Page<Commit>>(`/commits/${query({ project, limit })}`);

export type ConversationFilter = { project?: string; issue?: string; skill?: string; limit?: number };

export const listConversations = ({ project, issue, skill, limit = 2000 }: ConversationFilter = {}) =>
  apiRequest<Page<Conversation>>(`/conversations/${query({ project, issue, skill, limit })}`);

export const getConversation = (id: number) => apiRequest<Conversation>(`/conversations/${id}/`);

/** The conversation's whole session as the viewer reads it (slice 4c). */
export const getConversationTranscript = (id: number) => apiRequest<ConversationTranscript>(`/conversations/${id}/transcript/`);

/** Every project's resources.conf and the plugin's check of it (slice 5c). */
export const getResources = () => apiRequest<WorkspaceResources>("/resources/");

/** Read every project with a resources.conf again (staff): its instances, then its check, in Dagster. */
export const refreshResources = () =>
  apiRequest<WorkspaceResources & { asked: string[] }>("/resources/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });
