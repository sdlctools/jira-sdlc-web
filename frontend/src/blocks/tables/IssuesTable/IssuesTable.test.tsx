import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import IssuesTable from "./IssuesTable";
import { ISSUES } from "./fixtures";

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
});
