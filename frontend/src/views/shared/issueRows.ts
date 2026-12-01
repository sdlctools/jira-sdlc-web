import type { IssueRow } from "../../blocks/tables";
import type { Issue, Project } from "../../api/types";
import { projectSlots } from "../../lib/workspace/projectSlots";

/** The issue's page on its project's own Jira site (`jira_url` is a host, with or without its scheme). */
export function browseUrl(project: Pick<Project, "jira_url"> | undefined, key: string): string | undefined {
  const site = project?.jira_url?.trim();
  if (!site) return undefined;
  const base = /^https?:\/\//.test(site) ? site : `https://${site}`;
  return `${base.replace(/\/+$/, "")}/browse/${encodeURIComponent(key)}`;
}

/** API issues as `IssuesTable` rows, each carrying its own project's key, name, colour slot and site. */
export function issueRows(issues: readonly Issue[], projects: readonly Project[]): IssueRow[] {
  const bySlug = new Map(projects.map((p) => [p.slug, p]));
  const slot = projectSlots(projects.map((p) => p.slug));
  return issues.map((issue) => {
    const project = bySlug.get(issue.project);
    return {
      key: issue.key,
      summary: issue.summary,
      type: issue.type,
      status: issue.status,
      created: issue.created,
      updated: issue.updated,
      project: { slug: issue.project, key: project?.jira_key || issue.project, name: project?.name ?? issue.project, slot: slot(issue.project) },
      browseUrl: browseUrl(project, issue.key),
      kind: issue.kind,
      parentKey: issue.parent_key || undefined,
    };
  });
}
