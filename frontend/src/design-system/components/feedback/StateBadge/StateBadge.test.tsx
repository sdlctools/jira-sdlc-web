import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { expectNoAxeViolations } from "../../../../test/axe";
import StateBadge from "./StateBadge";
import { STATE_ICON, STATE_PALETTE } from "./states";

describe("StateBadge", () => {
  it("names the palette keys and icons of §0.3", () => {
    expect(STATE_PALETTE).toEqual({
      done: "success.main",
      running: "info.main",
      failed: "error.main",
      waiting: "warning.main",
      cancelled: "text.disabled",
      idle: "text.secondary",
    });
    expect(Object.keys(STATE_ICON).sort()).toEqual(["cancelled", "done", "failed", "idle", "running", "waiting"]);
  });

  it("shows icon and word in a chip by default, with its state on the root", async () => {
    render(<StateBadge state="running" label="Running" testId="probe" />);
    const badge = screen.getByTestId("probe");
    expect(badge).toHaveAttribute("data-state", "running");
    expect(badge).toHaveTextContent("Running");
    await expectNoAxeViolations(badge);
  });

  it("shows icon and word with no outline as text", () => {
    render(<StateBadge state="done" label="Done" variant="text" testId="probe" />);
    const badge = screen.getByTestId("probe");
    expect(badge).toHaveAttribute("data-state", "done");
    expect(badge).toHaveTextContent("Done");
    expect(badge.className).not.toContain("MuiChip");
  });

  it("shows only the icon, named by its label, as icon", async () => {
    render(<StateBadge state="failed" label="Failed" variant="icon" testId="probe" />);
    const badge = screen.getByTestId("probe");
    expect(badge).toHaveAttribute("data-state", "failed");
    expect(badge).toHaveAttribute("aria-label", "Failed");
    expect(screen.getByRole("img", { name: "Failed" })).toBe(badge);
    await expectNoAxeViolations(badge);
  });

  it("takes the medium size", () => {
    render(<StateBadge state="idle" label="Idle" size="medium" testId="probe" />);
    expect(screen.getByTestId("probe")).toHaveClass("MuiChip-sizeMedium");
  });
});
