import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { expectNoAxeViolations } from "../../../../test/axe";
import DagGraph from "./DagGraph";

const nodes = [
  { id: "A-1", heading: <a href="/a-1">A-1</a>, title: "The model", tone: "success.main", badge: <span>merged</span> },
  { id: "A-2", heading: "A-2", title: "The page", tone: "warning.main", badge: <span>ready</span>, action: <button type="button">Start</button> },
  { id: "A-3", heading: "A-3", title: "התיעוד", tone: "text.disabled", waiting: true, meta: "waits for A-1, A-2" },
];
const edges = [{ from: "A-1", to: "A-3", met: true }, { from: "A-2", to: "A-3", met: false }];
const base = { label: "Features", dependsText: (ids: string[]) => (ids.length ? `depends on ${ids.join(", ")}` : ""), emptyLabel: "No features.", testId: "probe" };

describe("DagGraph", () => {
  it("lists every node in order, each read with what it depends on, its controls real ones", async () => {
    render(<DagGraph nodes={nodes} edges={edges} start={{ title: "Start" }} end={{ title: "End", waiting: true }} {...base} />);
    const list = screen.getByRole("list", { name: "Features" });
    const items = screen.getAllByRole("listitem");
    expect(items.map((item) => item.textContent)).toEqual([
      "A-1mergedThe model", "A-2readyThe pageStart", "A-3התיעודwaits for A-1, A-2depends on A-1, A-2"]);
    expect(list).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "A-1" })).toHaveAttribute("href", "/a-1");
    expect(screen.getByRole("button", { name: "Start" })).toBeInTheDocument();
    expect(screen.getByTestId("probe-start")).toHaveTextContent("Start");
    expect(screen.getByTestId("probe-end")).toHaveTextContent("End");
    await expectNoAxeViolations(screen.getByTestId("probe"));
  });

  it("draws a met dependency solid and a waiting one dashed, left to right", () => {
    render(<DagGraph nodes={nodes} edges={edges} {...base} />);
    expect(screen.getByTestId("probe-edge-A-1-A-3")).toHaveAttribute("data-met", "true");
    expect(screen.getByTestId("probe-edge-A-1-A-3")).not.toHaveAttribute("stroke-dasharray");
    expect(screen.getByTestId("probe-edge-A-2-A-3")).toHaveAttribute("stroke-dasharray", "6 4");
    expect(screen.getByTestId("probe-node-A-1").parentElement?.parentElement).toHaveAttribute("dir", "ltr");
  });

  it("says when there is nothing to draw", () => {
    render(<DagGraph nodes={[]} edges={[]} {...base} />);
    expect(screen.getByTestId("probe-empty")).toHaveTextContent("No features.");
  });
});
