import { describe, expect, it } from "vitest";

import type { Issue, Project } from "../../api/types";
import { browseUrl, issueRows } from "./issueRows";

const project = (slug: string, jira_url: string) => ({ slug, name: slug.toUpperCase(), jira_key: slug.toUpperCase(), jira_url }) as Project;
const issue = (key: string, slug: string) => ({ key, project: slug, summary: "", type: "Task", status: "Done", created: "", updated: "" }) as Issue;

describe("issueRows", () => {
  it("links an issue to its own project's site, with or without a scheme", () => {
    expect(browseUrl(project("a", "a.atlassian.net"), "A-1")).toBe("https://a.atlassian.net/browse/A-1");
    expect(browseUrl(project("b", "https://b.atlassian.net/"), "B-1")).toBe("https://b.atlassian.net/browse/B-1");
    expect(browseUrl(project("c", ""), "C-1")).toBeUndefined();
  });

  it("gives each project its slot in slug order", () => {
    const rows = issueRows([issue("B-1", "b"), issue("A-1", "a")], [project("b", ""), project("a", "")]);
    expect(rows.map((r) => [r.key, r.project.slot])).toEqual([["B-1", 1], ["A-1", 0]]);
  });
});
