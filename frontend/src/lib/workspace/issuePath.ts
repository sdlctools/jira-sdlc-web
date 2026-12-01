/** What an issue is to the app (JSW-96, the server's `stories.kinds_of`): an Epic, a story (a Jira Story with sub-tasks), or work. */
export type IssueKind = "epic" | "story" | "issue";

/**
 * **The page an issue's link opens** (JSW-96), the one rule every issue link follows: an Epic its epic page
 * (`/epics/<KEY>`, never a work issue's), a story its story page (`/stories/<KEY>`), any other issue its own view
 * (`/issues/<KEY>`). The kind is the server's (`stories.kinds_of`), never re-derived here.
 */
export function issuePath(key: string, kind: IssueKind | "" | undefined): string {
  const segment = kind === "epic" ? "epics" : kind === "story" ? "stories" : "issues";
  return `/${segment}/${key}`;
}
