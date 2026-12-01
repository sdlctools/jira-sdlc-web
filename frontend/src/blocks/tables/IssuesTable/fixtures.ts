import type { IssueRow } from "./IssuesTable";

/** Issues as imported (2026-11-24), newest first. */
export const ISSUES: IssueRow[] = [
  { key: "JWC-38", summary: "Add Muse conversation support (own table, end-to-end)", type: "Story", status: "In Review", created: "2026-11-09T10:00:00.000+0200", updated: "2026-11-10T09:00:00.000+0200", project: { slug: "github-web-viewer", key: "JWC", name: "Jira SDLC tools - Web client", slot: 4 }, browseUrl: "https://example.atlassian.net/browse/JWC-38" },
  { key: "THS-44", summary: "hair, head, ears fit fixes", type: "Task", status: "To Do", created: "2026-11-09T08:00:00.000+0200", updated: "2026-11-09T08:00:00.000+0200", project: { slug: "talking-head.dev", key: "THS", name: "Talking Head Studio", slot: 9 } },
  { key: "CTA-271", summary: "Library: Positions collections — pool of positions", type: "Story", status: "Done", created: "2026-11-06T12:00:00.000+0200", updated: "2026-11-08T12:00:00.000+0200", project: { slug: "chessapp-analyze-v1", key: "CTA", name: "Chess Trainer App", slot: 1 } },
  { key: "THS-42", summary: "Directions implementation", type: "Task", status: "In Progress", created: "2026-11-06T09:00:00.000+0200", updated: "2026-11-07T09:00:00.000+0200", project: { slug: "talking-head.dev", key: "THS", name: "Talking Head Studio", slot: 9 } },
];

/** An epic holding a task and a story, the story its feature; an issue with no epic (JSW-96). */
const JSW = { slug: "jsw", key: "JSW", name: "jira-sdlc workspace", slot: 0 };
export const TREE: IssueRow[] = [
  { key: "JSW-84", summary: "Jobs", type: "Epic", status: "In Progress", created: "2026-11-20T10:00:00Z", updated: "2026-11-30T10:00:00Z", project: JSW, kind: "epic" },
  { key: "JSW-62", summary: "Job runs", type: "Task", status: "Done", created: "2026-11-21T10:00:00Z", updated: "2026-11-25T10:00:00Z", project: JSW, kind: "issue", parentKey: "JSW-84" },
  { key: "JSW-70", summary: "Job pages", type: "Story", status: "In Progress", created: "2026-11-22T10:00:00Z", updated: "2026-11-29T10:00:00Z", project: JSW, kind: "story", parentKey: "JSW-84" },
  { key: "JSW-71", summary: "The tree view", type: "Subtask", status: "To Do", created: "2026-11-23T10:00:00Z", updated: "2026-11-23T10:00:00Z", project: JSW, kind: "issue", parentKey: "JSW-70" },
  { key: "JSW-90", summary: "On its own", type: "Bug", status: "To Do", created: "2026-11-24T10:00:00Z", updated: "2026-11-24T10:00:00Z", project: JSW, kind: "issue" },
];
