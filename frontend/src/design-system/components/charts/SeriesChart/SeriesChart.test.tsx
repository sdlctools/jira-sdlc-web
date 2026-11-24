import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { expectNoAxeViolations } from "../../../../test/axe";
import SeriesChart from "./SeriesChart";

describe("SeriesChart", () => {
  it("is an image named by its label and described in words", async () => {
    render(<SeriesChart values={[10, 20, 30]} label="Context size" description="Grew from 10 to 30." testId="c" />);
    const chart = screen.getByRole("img", { name: "Context size" });
    expect(chart).toHaveAccessibleDescription("Grew from 10 to 30.");
    expect(chart).toHaveAttribute("dir", "ltr");
    await expectNoAxeViolations(chart.parentElement!);
  });

  it("marks the end with its figure, and a point's figure as its tooltip", () => {
    render(<SeriesChart values={[1_000, 2_000, 3_500]} label="Context" endLabel="At the end" formatValue={(v) => `${v / 1000}K`} pointTitle={(i, v) => `Call ${i + 1}: ${v}`} testId="c" />);
    expect(screen.getByTestId("c-end-label")).toHaveTextContent("At the end · 3.5K");
    expect(screen.getAllByTestId("c-point")).toHaveLength(3);
    expect(screen.getAllByTestId("c-point")[1]).toHaveTextContent("Call 2: 2000");
    expect(screen.queryByTestId("c-peak")).toBeNull();
  });

  it("marks an earlier peak, only when asked", () => {
    const { rerender } = render(<SeriesChart values={[5, 90, 40]} label="Context" peakLabel="Peak" testId="c" />);
    expect(screen.getByTestId("c-peak")).toBeInTheDocument();
    expect(screen.getByTestId("c")).toHaveTextContent("Peak · 90");
    rerender(<SeriesChart values={[5, 90, 40]} label="Context" testId="c" />);
    expect(screen.queryByTestId("c-peak")).toBeNull();
  });

  it("draws nothing for no values, and one value in the middle", () => {
    const { rerender } = render(<SeriesChart values={[]} label="Context" testId="c" />);
    expect(screen.queryByTestId("c-line")).toBeNull();
    expect(screen.queryByTestId("c-end")).toBeNull();
    rerender(<SeriesChart values={[7]} label="Context" testId="c" />);
    expect(screen.getByTestId("c-line")).toHaveAttribute("d", "M500.00,15.00");
  });

  it("needs a label", () => {
    // @ts-expect-error: a chart is named.
    render(<SeriesChart values={[1]} testId="c" />);
  });
});
