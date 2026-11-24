import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { expectNoAxeViolations } from "../../../test/axe";
import TrendTile from "./TrendTile";
import { COMMITS } from "./fixtures";

describe("TrendTile", () => {
  it("shows the figure, its change and its shape", async () => {
    render(<TrendTile label="Commits" value="3,596" notMeasuredLabel="Not collected" changePct={COMMITS.change_pct} values={COMMITS.values} sparklineLabel="Commits per day" testId="t" />);
    expect(screen.getByRole("heading", { name: "Commits" })).toBeInTheDocument();
    expect(screen.getByTestId("t-value")).toHaveTextContent("3,596");
    expect(screen.getByTestId("t-change")).toHaveTextContent("-15%");
    expect(screen.getByRole("img", { name: "Commits per day" })).toBeInTheDocument();
    await expectNoAxeViolations(screen.getByTestId("t"));
  });

  it("says a figure was never measured, and shows no change without one", () => {
    render(<TrendTile label="Tokens" value={null} notMeasuredLabel="Not collected" changePct={null} values={[]} sparklineLabel="Tokens per day" testId="t" />);
    expect(screen.getByTestId("t-value")).toHaveTextContent("Not collected");
    expect(screen.queryByTestId("t-change")).toBeNull();
  });
});
