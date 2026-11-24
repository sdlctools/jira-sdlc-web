import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { expectNoAxeViolations } from "../../../../test/axe";
import StackedChart from "./StackedChart";

const AXIS = ["2026-11-01", "2026-11-02", "2026-11-03"];
const SERIES = [
  { id: "a", label: "CED", values: [1, 0, 2], slot: 0 },
  { id: "b", label: "JST", values: [3, 1, 0], slot: 1 },
];

describe("StackedChart", () => {
  it("is an image named by its label, with a legend and the largest total", async () => {
    render(<StackedChart axis={AXIS} series={SERIES} label="Tokens per day" description="Two projects." testId="c" />);
    const img = screen.getByRole("img", { name: "Tokens per day" });
    expect(img).toHaveAccessibleDescription("Two projects.");
    expect(screen.getByTestId("c-legend-a")).toHaveTextContent("CED");
    expect(screen.getByTestId("c-max")).toHaveTextContent("4");
    expect(screen.getByTestId("c-series-b")).toBeInTheDocument();
    await expectNoAxeViolations(screen.getByTestId("c"));
  });

  it("lists every series' value at a slot in its tooltip", () => {
    render(<StackedChart axis={AXIS} series={SERIES} variant="bars" label="Commits" testId="c" />);
    const slots = screen.getAllByTestId("c-slot");
    expect(slots).toHaveLength(3);
    expect(slots[0]).toHaveTextContent("2026-11-01");
    expect(slots[0].textContent).toContain("CED: 1");
    expect(slots[0].textContent).toContain("JST: 3");
    expect(slots[1].textContent).not.toContain("CED");
  });

  it("draws markers and nothing for an empty axis", () => {
    const { rerender } = render(<StackedChart axis={AXIS} series={SERIES} markers={[{ index: 2, title: "v0.1.0" }]} label="C" testId="c" />);
    expect(screen.getByTestId("c-marker")).toHaveTextContent("v0.1.0");
    rerender(<StackedChart axis={[]} series={[]} label="C" testId="c" />);
    expect(screen.queryByTestId("c-slot")).toBeNull();
    expect(screen.queryByTestId("c-max")).toBeNull();
  });
});
