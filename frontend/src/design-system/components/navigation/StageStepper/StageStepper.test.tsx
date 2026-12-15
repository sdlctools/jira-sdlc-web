import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "../../../../test/axe";
import StageStepper from "./StageStepper";

const STATES = {
  done: "done",
  running: "in progress",
  failed: "failed",
  warning: "needs you",
  waiting: "to come",
  skipped: "skipped",
  unknown: "unknown",
};

describe("StageStepper", () => {
  it("is a named, ordered list of stages, each with its state in words and in data-state, the current one marked", async () => {
    render(
      <StageStepper
        ariaLabel="Stages"
        stateLabels={STATES}
        items={[
          { id: "a", label: "Plan", state: "done", detail: "May 3" },
          { id: "b", label: "Build", state: "running", current: true },
          { id: "c", label: "Check", state: "skipped", detail: "not needed" },
          { id: "d", label: "Ship", state: "waiting" },
          { id: "e", label: "Close", state: "unknown" },
        ]}
        testId="probe"
      />,
    );
    const list = screen.getByRole("list", { name: "Stages" });
    expect(list.tagName).toBe("OL");
    const items = within(list).getAllByRole("listitem");
    expect(items.map((item) => item.textContent)).toEqual(["PlandoneMay 3", "Buildin progress", "Checkskippednot needed", "Shipto come", "Closeunknown"]);
    expect(items[1]).toHaveAttribute("aria-current", "step");
    expect(items[0]).not.toHaveAttribute("aria-current");
    expect(screen.getByTestId("probe-c")).toHaveAttribute("data-state", "skipped");
    expect(screen.getByTestId("probe-b")).toHaveAttribute("data-current", "true");
    await expectNoAxeViolations(list);
  });

  it("makes a stage with onSelect a button, by keyboard too, and its action a link of its own beside it", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    const onAction = vi.fn();
    render(
      <StageStepper
        ariaLabel="Stages"
        stateLabels={STATES}
        items={[
          { id: "a", label: "Plan", state: "done", onSelect },
          { id: "b", label: "Sign", state: "warning", current: true, action: { label: "Sign it", link: { href: "#sign" } } },
          { id: "c", label: "Send", state: "failed", action: { label: "Try again", onClick: onAction } },
        ]}
        testId="probe"
      />,
    );
    const open = screen.getByRole("button", { name: "Plan done" });
    await user.click(open);
    expect(onSelect).toHaveBeenCalledTimes(1);
    open.focus();
    await user.keyboard("{Enter}");
    expect(onSelect).toHaveBeenCalledTimes(2);

    expect(screen.getByRole("link", { name: "Sign it" })).toHaveAttribute("href", "#sign");
    expect(within(screen.getByTestId("probe-b")).queryByRole("button")).toBeNull();  // no stage button without onSelect
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(onAction).toHaveBeenCalledTimes(1);
    await expectNoAxeViolations(screen.getByRole("list", { name: "Stages" }));
  });

  it("colours the lines only as far as the process has reached: not into a stage still to come", () => {
    render(
      <StageStepper
        ariaLabel="Stages"
        stateLabels={STATES}
        items={[
          { id: "a", label: "Plan", state: "unknown" },
          { id: "b", label: "Sign", state: "done" },
          { id: "c", label: "Check", state: "skipped" },
          { id: "d", label: "Send", state: "warning", current: true },
          { id: "e", label: "Close", state: "waiting" },
        ]}
        testId="probe"
      />,
    );
    const reached = (id: string) => screen.getByTestId(`probe-${id}-connector`).dataset.reached;
    expect(["a", "b", "c", "d"].map(reached)).toEqual(["true", "true", "true", "false"]);
    expect(screen.queryByTestId("probe-e-connector")).toBeNull();
  });

  it("leaves the line after a skipped stage plain when the next is still to come", () => {
    render(
      <StageStepper
        ariaLabel="Stages"
        stateLabels={STATES}
        items={[{ id: "a", label: "Check", state: "skipped" }, { id: "b", label: "Send", state: "waiting" }]}
        testId="probe"
      />,
    );
    expect(screen.getByTestId("probe-a-connector")).toHaveAttribute("data-reached", "false");
  });

  it("requires its words: a name for the list and a word for every state", () => {
    // @ts-expect-error -- the list's accessible name is required
    render(<StageStepper stateLabels={STATES} items={[]} testId="probe" />);
    // @ts-expect-error -- every state's word is required, skipped and unknown included
    render(<StageStepper ariaLabel="Stages" stateLabels={{ done: "done" }} items={[]} testId="probe2" />);
    expect(screen.getByTestId("probe2")).toBeInTheDocument();
  });
});
