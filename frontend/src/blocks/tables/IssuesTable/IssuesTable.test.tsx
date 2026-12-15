import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import IssuesTable from "./IssuesTable";
import { ISSUES, TREE } from "./fixtures";

describe("IssuesTable", () => {
  it("lists issues newest first, linking a key to its own Jira site", () => {
    render(<IssuesTable rows={ISSUES} ariaLabel="Issues" testId="t" />);
    const table = screen.getByRole("table", { name: "Issues" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows[0]).toHaveTextContent("JWC-38");
    expect(screen.getByRole("link", { name: "JWC-38" })).toHaveAttribute("href", "https://example.atlassian.net/browse/JWC-38");
    expect(within(table).queryByRole("link", { name: "THS-44" })).toBeNull();
    expect(screen.getByTestId("t-project-CTA-271")).toHaveAccessibleName("Chess Trainer App");
  });

  it("links a key to the issue's view, with its Jira page an icon beside it", () => {
    render(<IssuesTable rows={ISSUES} issueLink={(r) => ({ href: `/issues/${r.key}` })} ariaLabel="Issues" testId="t" />);
    expect(screen.getByRole("link", { name: "JWC-38" })).toHaveAttribute("href", "/issues/JWC-38");
    expect(screen.getByRole("link", { name: "Open JWC-38 in Jira" })).toHaveAttribute("href", "https://example.atlassian.net/browse/JWC-38");
    // An issue whose site isn't known has its view, and no Jira icon.
    expect(screen.getByRole("link", { name: "THS-44" })).toHaveAttribute("href", "/issues/THS-44");
    expect(screen.queryByRole("link", { name: "Open THS-44 in Jira" })).toBeNull();
  });

  it("sorts by a column", async () => {
    render(<IssuesTable rows={ISSUES} ariaLabel="Issues" testId="t" />);
    await userEvent.click(screen.getByRole("button", { name: "Key" }));
    const rows = within(screen.getByRole("table")).getAllByRole("row").slice(1);
    expect(rows[0]).toHaveTextContent("CTA-271");
  });

  it("leaves the project column out for one project, and says no match when filtered", () => {
    const { rerender } = render(<IssuesTable rows={ISSUES} showProject={false} ariaLabel="Issues" testId="t" />);
    expect(screen.queryByRole("columnheader", { name: "Project" })).toBeNull();
    rerender(<IssuesTable rows={[]} filtered ariaLabel="Issues" testId="t" />);
    expect(screen.getByTestId("t-no-match")).toHaveTextContent("No issue matches.");
  });

  describe("as a tree (JSW-96)", () => {
    const keys = () => within(screen.getByRole("table")).getAllByRole("row").slice(1).map((r) => r.getAttribute("data-testid")?.replace("t-row-", ""));

    it("shows the top level closed, each level sorted, a branch opening its children under it", async () => {
      const user = userEvent.setup();
      render(<IssuesTable rows={TREE} tree={{}} ariaLabel="Issues" testId="t" />);
      expect(keys()).toEqual(["JSW-90", "JSW-84"]); // newest first
      expect(screen.queryByTestId("t-toggle-JSW-90")).toBeNull(); // a leaf has no chevron
      await user.click(screen.getByRole("button", { name: "Show what JSW-84 holds" }));
      expect(keys()).toEqual(["JSW-90", "JSW-84", "JSW-70", "JSW-62"]);
      await user.click(screen.getByRole("button", { name: "Show what JSW-70 holds" }));
      expect(keys()).toEqual(["JSW-90", "JSW-84", "JSW-70", "JSW-71", "JSW-62"]);
      // A sort reorders each level, the children staying under their parent.
      await user.click(screen.getByRole("button", { name: "Key" }));
      expect(keys()).toEqual(["JSW-84", "JSW-62", "JSW-70", "JSW-71", "JSW-90"]);
      await user.click(screen.getByRole("button", { name: "Hide what JSW-84 holds" }));
      expect(keys()).toEqual(["JSW-84", "JSW-90"]);
    });

    it("opens the rows it is told to, a new set forgetting the reader's toggles; a parent not among the rows leaves its child on top", async () => {
      const user = userEvent.setup();
      const { rerender } = render(<IssuesTable rows={TREE} tree={{ open: new Set(["JSW-84"]) }} ariaLabel="Issues" testId="t" />);
      expect(keys()).toEqual(["JSW-90", "JSW-84", "JSW-70", "JSW-62"]);
      await user.click(screen.getByRole("button", { name: "Hide what JSW-84 holds" }));
      expect(keys()).toEqual(["JSW-90", "JSW-84"]);
      rerender(<IssuesTable rows={TREE} tree={{ open: new Set(["JSW-84", "JSW-70"]) }} ariaLabel="Issues" testId="t" />);
      expect(keys()).toEqual(["JSW-90", "JSW-84", "JSW-70", "JSW-71", "JSW-62"]);
      rerender(<IssuesTable rows={TREE.filter((r) => r.key !== "JSW-84")} tree={{}} ariaLabel="Issues" testId="t" />);
      expect(keys()).toEqual(["JSW-90", "JSW-70", "JSW-62"]);
    });
  });
});
