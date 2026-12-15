import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { expectNoAxeViolations } from "../../../../test/axe";
import AttentionMark from "./AttentionMark";
import { createTheme } from "@mui/material/styles";

import { ATTENTION_PALETTE, attentionEdge } from "./attention";

describe("AttentionMark", () => {
  it("is an icon named by its label", async () => {
    render(<AttentionMark label="Needs you" testId="probe" />);
    const mark = screen.getByRole("img", { name: "Needs you" });
    expect(mark).toHaveAttribute("data-testid", "probe");
    await expectNoAxeViolations(mark);
  });

  it("marks in the warning colour, its edge at the inline start", () => {
    expect(ATTENTION_PALETTE).toBe("warning.main");
    const theme = createTheme();
    expect(attentionEdge(theme)).toEqual({ borderInlineStartWidth: 4, borderInlineStartStyle: "solid", borderInlineStartColor: theme.palette.warning.main });
    // Under CSS variables, the variable: it follows light and dark.
    const vars = createTheme({ cssVariables: true });
    expect(attentionEdge(vars).borderInlineStartColor).toMatch(/^var\(--mui-palette-warning-main/);
  });
});
