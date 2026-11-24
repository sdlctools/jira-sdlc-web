import type { IssueRow } from "./IssuesTable";

/** Issues as imported (2026-11-24), newest first. */
export const ISSUES: IssueRow[] = [
  { key: "JWC-38", summary: "Add Muse conversation support (own table, end-to-end)", type: "Story", status: "In Review", created: "2026-11-09T10:00:00.000+0200", updated: "2026-11-10T09:00:00.000+0200", project: { slug: "github-web-viewer", key: "JWC", name: "Jira SDLC tools - Web client", slot: 4 }, browseUrl: "https://example.atlassian.net/browse/JWC-38" },
  { key: "THS-44", summary: "hair, head, ears fit fixes", type: "Task", status: "To Do", created: "2026-11-09T08:00:00.000+0200", updated: "2026-11-09T08:00:00.000+0200", project: { slug: "talking-head.dev", key: "THS", name: "Talking Head Studio", slot: 9 } },
  { key: "CTA-271", summary: "Library: Positions collections — pool of positions", type: "Story", status: "Done", created: "2026-11-06T12:00:00.000+0200", updated: "2026-11-08T12:00:00.000+0200", project: { slug: "chessapp-analyze-v1", key: "CTA", name: "Chess Trainer App", slot: 1 } },
  { key: "THS-42", summary: "Directions implementation", type: "Task", status: "In Progress", created: "2026-11-06T09:00:00.000+0200", updated: "2026-11-07T09:00:00.000+0200", project: { slug: "talking-head.dev", key: "THS", name: "Talking Head Studio", slot: 9 } },
];
