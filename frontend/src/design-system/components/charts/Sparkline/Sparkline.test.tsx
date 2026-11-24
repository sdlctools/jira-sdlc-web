import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { expectNoAxeViolations } from "../../../../test/axe";
import Sparkline from "./Sparkline";

describe("Sparkline", () => {
  it("is an image named by its label, read left to right", async () => {
    render(<Sparkline values={[1, 3, 2]} label="Commits per day" testId="s" />);
    const img = screen.getByRole("img", { name: "Commits per day" });
    expect(img).toHaveAttribute("dir", "ltr");
    expect(screen.getByTestId("s-line").getAttribute("d")).toMatch(/^M0\.0,/);
    await expectNoAxeViolations(img.parentElement!);
  });

  it("draws nothing for no values, and a flat line at the bottom for zeros", () => {
    const { rerender } = render(<Sparkline values={[]} label="None" testId="s" />);
    expect(screen.queryByTestId("s-line")).toBeNull();
    rerender(<Sparkline values={[0, 0]} label="Zeros" testId="s" />);
    expect(screen.getByTestId("s-line")).toHaveAttribute("d", "M0.0,39.0 L300.0,39.0");
  });
});
