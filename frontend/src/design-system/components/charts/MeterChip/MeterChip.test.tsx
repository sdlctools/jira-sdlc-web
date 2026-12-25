import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { expectNoAxeViolations } from "../../../../test/axe";
import MeterChip from "./MeterChip";
import { meterTone } from "./meterTone";

describe("MeterChip", () => {
  it("is a meter named by its label, its exact numbers its value text and tooltip", async () => {
    render(<MeterChip value={275_000} max={1_000_000} text="275K / 1M" label="Context" description="275,000 of 1,000,000 tokens (28%)" warnAt={0.7} highAt={0.85} testId="m" />);
    const meter = screen.getByRole("meter", { name: "Context" });
    expect(meter).toHaveAttribute("aria-valuenow", "275000");
    expect(meter).toHaveAttribute("aria-valuemax", "1000000");
    expect(meter).toHaveAttribute("aria-valuetext", "275,000 of 1,000,000 tokens (28%)");
    expect(meter).toHaveAttribute("title", "275,000 of 1,000,000 tokens (28%)");
    expect(meter).toHaveTextContent("275K / 1M");
    expect(meter).toHaveAttribute("data-tone", "neutral");
    expect(screen.getByTestId("m-fill").style.width).toBe("27.5%");
    await expectNoAxeViolations(meter.parentElement!);
  });

  it("turns warning from the warning mark and error from the high one", () => {
    const { rerender } = render(<MeterChip value={70} max={100} text="70" label="C" warnAt={0.7} highAt={0.85} testId="m" />);
    expect(screen.getByTestId("m")).toHaveAttribute("data-tone", "warning");
    rerender(<MeterChip value={85} max={100} text="85" label="C" warnAt={0.7} highAt={0.85} testId="m" />);
    expect(screen.getByTestId("m")).toHaveAttribute("data-tone", "error");
    rerender(<MeterChip value={150} max={100} text="150" label="C" warnAt={0.7} highAt={0.85} testId="m" />);
    expect(screen.getByTestId("m-fill").style.width).toBe("100%");  // never past the end
    expect(meterTone(0.69, 0.7, 0.85)).toBe("neutral");
    expect(meterTone(null, 0.7, 0.85)).toBe("neutral");
  });

  it("draws no bar and makes up no share for an unknown whole", () => {
    render(<MeterChip value={300_000} max={null} text="300K · window unknown" label="Context" warnAt={0.7} highAt={0.85} testId="m" />);
    expect(screen.queryByRole("meter")).toBeNull();
    expect(screen.queryByTestId("m-fill")).toBeNull();
    expect(screen.getByTestId("m")).toHaveTextContent("Context 300K · window unknown");
    expect(getComputedStyle(screen.getByTestId("m")).position).toBe("relative");  // its hidden label is laid out in it
  });

  it("shows a caption before its text when given", () => {
    render(<MeterChip value={5} max={10} text="5 / 10" label="Context" caption="Context" warnAt={0.7} highAt={0.85} testId="m" />);
    expect(screen.getByRole("meter", { name: "Context" })).toHaveTextContent("Context5 / 10");
  });

  it("stays the same meter without its outline", () => {
    render(<MeterChip value={8} max={10} text="8 / 10" label="Context" plain warnAt={0.7} highAt={0.85} testId="m" />);
    const meter = screen.getByRole("meter", { name: "Context" });
    expect(meter).toHaveAttribute("data-tone", "warning");
    expect(getComputedStyle(meter).borderStyle).not.toBe("solid");
  });
});
