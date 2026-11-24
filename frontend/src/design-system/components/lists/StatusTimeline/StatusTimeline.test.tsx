import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";

import { expectNoAxeViolations } from "../../../../test/axe";
import StatusTimeline from "./StatusTimeline";

const STATES = { done: "done", running: "running", failed: "failed", warning: "check it", waiting: "waiting" };

describe("StatusTimeline", () => {
  it("is a named list of stages, each with its state in words and in data-state, and its detail", async () => {
    render(
      <StatusTimeline
        ariaLabel="Stages"
        stateLabels={STATES}
        items={[
          { id: "a", label: "Fetch", state: "done", detail: "3 of 3" },
          { id: "b", label: "Build", state: "running" },
          { id: "c", label: "Ship", state: "waiting" },
        ]}
        testId="probe"
      />,
    );
    const list = screen.getByRole("list", { name: "Stages" });
    const items = within(list).getAllByRole("listitem");
    expect(items.map((item) => item.textContent)).toEqual(["Fetch — done3 of 3", "Build — running", "Ship — waiting"]);
    expect(screen.getByTestId("probe-b")).toHaveAttribute("data-state", "running");
    await expectNoAxeViolations(list);
  });

  it("joins stages with a connector, none after the last", () => {
    render(
      <StatusTimeline
        ariaLabel="Stages"
        stateLabels={STATES}
        items={[
          { id: "a", label: "A", state: "failed" },
          { id: "b", label: "B", state: "warning" },
        ]}
        testId="probe"
      />,
    );
    expect(screen.getByTestId("probe-a-connector")).toBeInTheDocument();
    expect(screen.queryByTestId("probe-b-connector")).toBeNull();
  });

  it("lays the stages across when horizontal: same list, names, states and details, a line between dots", async () => {
    render(
      <StatusTimeline
        ariaLabel="Stages"
        stateLabels={STATES}
        orientation="horizontal"
        items={[
          { id: "a", label: "Fetch", state: "done", detail: "3 of 3" },
          { id: "b", label: "Build", state: "running" },
        ]}
        testId="probe"
      />,
    );
    const list = screen.getByRole("list", { name: "Stages" });
    expect(within(list).getAllByRole("listitem").map((item) => item.textContent)).toEqual(["Fetchdone3 of 3", "Buildrunning"]);
    expect(screen.getByTestId("probe-a")).toHaveAttribute("data-state", "done");
    await expectNoAxeViolations(list);
  });
});
