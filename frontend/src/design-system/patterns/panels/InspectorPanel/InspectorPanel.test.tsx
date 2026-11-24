import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "../../../../test/axe";
import InspectorPanel from "./InspectorPanel";

const TABS = [
  { id: "overview", label: "Overview", content: <p>Overview body</p> },
  { id: "checks", label: "Checks", content: <p>Checks body</p> },
  { id: "reviews", label: "Reviews", content: <p>Reviews body</p> },
];

describe("InspectorPanel", () => {
  it("shows the first tab, its title, and switches tabs", async () => {
    const user = userEvent.setup();
    render(<InspectorPanel title="Turn 35" subtitle="t1" tabs={TABS} closeLabel="Close" ariaLabel="Inspector" testId="probe" />);
    expect(screen.getByRole("complementary", { name: "Inspector" })).toBeInTheDocument();
    expect(screen.getByText("Overview body")).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Checks" }));
    expect(screen.getByText("Checks body")).toBeInTheDocument();
    expect(screen.queryByText("Overview body")).toBeNull();
    await expectNoAxeViolations(screen.getByTestId("probe"));
  });

  it("reports tab changes and honours a controlled tab", async () => {
    const user = userEvent.setup();
    const onTabChange = vi.fn();
    render(
      <InspectorPanel title="Turn 35" tabs={TABS} tab="reviews" onTabChange={onTabChange} closeLabel="Close" ariaLabel="Inspector" testId="probe" />,
    );
    expect(screen.getByText("Reviews body")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Overview" }));
    expect(onTabChange).toHaveBeenCalledWith("overview");
    // Controlled: the caller still owns the tab, so Reviews stays.
    expect(screen.getByText("Reviews body")).toBeInTheDocument();
  });

  it("closes from its button and from Escape inside the panel", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(<InspectorPanel title="Turn 35" tabs={TABS} onClose={onClose} closeLabel="Close panel" ariaLabel="Inspector" testId="probe" />);

    await user.click(screen.getByRole("button", { name: "Close panel" }));
    expect(onClose).toHaveBeenCalledTimes(1);

    screen.getByRole("tab", { name: "Overview" }).focus();
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("has no close button without onClose", () => {
    render(<InspectorPanel title="Turn 35" tabs={TABS} closeLabel="Close panel" ariaLabel="Inspector" testId="probe" />);
    expect(screen.queryByRole("button", { name: "Close panel" })).toBeNull();
  });
});
