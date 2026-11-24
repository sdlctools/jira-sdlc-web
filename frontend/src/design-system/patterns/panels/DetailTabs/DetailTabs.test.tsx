import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "../../../../test/axe";
import DetailTabs from "./DetailTabs";

const TABS = [
  { id: "requirements", label: "Requirements", content: <p>Requirements body</p> },
  { id: "plans", label: "Plans", content: <p>Plans body</p> },
  { id: "usage", label: "Token use", content: <p>Usage body</p> },
];

describe("DetailTabs", () => {
  it("shows the first tab and the aside, and switches tabs", async () => {
    const user = userEvent.setup();
    render(<DetailTabs tabs={TABS} aside={<p>Status: done</p>} asideLabel="Summary" tabsLabel="Sections" testId="probe" />);
    expect(screen.getByText("Requirements body")).toBeInTheDocument();
    expect(screen.getByRole("complementary", { name: "Summary" })).toHaveTextContent("Status: done");
    expect(screen.getByRole("tablist", { name: "Sections" })).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Plans" }));
    expect(screen.getByText("Plans body")).toBeInTheDocument();
    expect(screen.queryByText("Requirements body")).toBeNull();
    expect(screen.getByTestId("probe-panel")).toHaveAttribute("aria-labelledby", "probe-tab-plans");
    expect(screen.getByTestId("probe-tab-plans")).toHaveAttribute("aria-selected", "true");
    await expectNoAxeViolations(screen.getByTestId("probe"));
  });

  it("reports tab changes and honours a controlled tab", async () => {
    const user = userEvent.setup();
    const onTabChange = vi.fn();
    render(<DetailTabs tabs={TABS} tab="usage" onTabChange={onTabChange} asideLabel="Summary" tabsLabel="Sections" testId="probe" />);
    expect(screen.getByText("Usage body")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Plans" }));
    expect(onTabChange).toHaveBeenCalledWith("plans");
    // Controlled: the caller owns the tab, so Token use stays.
    expect(screen.getByText("Usage body")).toBeInTheDocument();
  });

  it("shows the first tab for a tab no entry names, and no aside when none is given", () => {
    render(<DetailTabs tabs={TABS} tab="nope" asideLabel="Summary" tabsLabel="Sections" testId="probe" />);
    expect(screen.getByText("Requirements body")).toBeInTheDocument();
    expect(screen.queryByTestId("probe-aside")).toBeNull();
  });
});
