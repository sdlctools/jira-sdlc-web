import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import TimeAxis from "./TimeAxis";
import { createTimeScale } from "./timeScale";

const CHAR_PX = 6;
const labelBox = (el: Element) => {
  const x = Number(el.getAttribute("x"));
  const w = (el.textContent ?? "").length * CHAR_PX;
  const anchor = el.getAttribute("text-anchor");
  return anchor === "start" ? { left: x, right: x + w } : anchor === "end" ? { left: x - w, right: x } : { left: x - w / 2, right: x + w / 2 };
};
const tickLabels = (container: HTMLElement) => [...container.querySelectorAll('[data-testid^="axis-tick-label-"]')];

describe("TimeAxis", () => {
  it("renders ticks, a gap break with its duration, and the now line", () => {
    const gap = { start: 30 * 60_000, end: 30 * 60_000 + 8 * 3_600_000 };
    const scale = createTimeScale({ range: { start: 0, end: 9 * 3_600_000 }, width: 600, gaps: [gap], gapWidth: 28 });
    render(<TimeAxis scale={scale} now={60_000} nowLabel="Now" testId="axis" />);
    expect(screen.getByTestId("axis")).toBeInTheDocument();
    expect(screen.getByTestId(`axis-gap-${gap.start}`)).toBeInTheDocument();
    expect(screen.getByTestId(`axis-gap-${gap.start}`)).toHaveTextContent("8h");
    expect(screen.getByTestId("axis-now")).toBeInTheDocument();
  });
  it("omits the now line outside the range", () => {
    const scale = createTimeScale({ range: { start: 0, end: 60_000 }, width: 300 });
    render(<TimeAxis scale={scale} now={999_999} nowLabel="Now" testId="axis" />);
    expect(screen.queryByTestId("axis-now")).toBeNull();
  });

  it("is aria-hidden when it has no label, and an image when it has one", () => {
    const scale = createTimeScale({ range: { start: 0, end: 60_000 }, width: 300 });
    const { rerender } = render(<TimeAxis scale={scale} testId="axis" />);
    expect(screen.getByTestId("axis")).toHaveAttribute("aria-hidden", "true");
    rerender(<TimeAxis scale={scale} now={30_000} nowLabel="Now" testId="axis" />);
    expect(screen.getByRole("img", { name: "Now" })).toBeInTheDocument();
  });

  it("puts the gap duration below the axis line, centred in the break", () => {
    const gap = { start: 3_600_000, end: 3_600_000 + 8.5 * 3_600_000 };
    const scale = createTimeScale({ range: { start: 0, end: 10 * 3_600_000 }, width: 600, gaps: [gap], gapWidth: 28 });
    render(<TimeAxis scale={scale} testId="axis" />);
    const lineY = Number(screen.getByTestId("axis-line").getAttribute("y1"));
    const label = screen.getByTestId(`axis-gap-label-${gap.start}`);
    expect(label).toHaveTextContent("8h 30m");
    expect(Number(label.getAttribute("y"))).toBeGreaterThan(lineY);
    const centre = (scale.x(gap.start) + scale.x(gap.end)) / 2;
    expect(Number(label.getAttribute("x"))).toBeCloseTo(centre);
  });

  it("keeps tick labels non-overlapping, out of the gap zone, with labels on both sides of a gap", () => {
    const gap = { start: 3_600_000, end: 3_600_000 + 7.5 * 3_600_000 };
    const scale = createTimeScale({ range: { start: 0, end: 9 * 3_600_000 }, width: 600, gaps: [gap], gapWidth: 28 });
    const { container } = render(<TimeAxis scale={scale} testId="axis" />);
    const labels = tickLabels(container);
    expect(labels.length).toBeGreaterThan(0);
    const times = labels.map((el) => Number(el.getAttribute("data-testid")?.replace("axis-tick-label-", "")));
    expect(times.some((t) => t < gap.start)).toBe(true);
    expect(times.some((t) => t > gap.end)).toBe(true);
    const boxes = labels.map(labelBox).sort((a, b) => a.left - b.left);
    for (let i = 1; i < boxes.length; i += 1) expect(boxes[i].left).toBeGreaterThanOrEqual(boxes[i - 1].right);
    const gapLeft = scale.x(gap.start);
    const gapRight = scale.x(gap.end);
    for (const box of boxes) expect(box.right <= gapLeft - 24 || box.left >= gapRight + 24).toBe(true);
  });

  it("clamps the first and last tick labels inside the axis", () => {
    const scale = createTimeScale({ range: { start: 0, end: 120_000 }, width: 120 });
    const { container } = render(<TimeAxis scale={scale} testId="axis" />);
    const labels = tickLabels(container);
    expect(labels.length).toBeGreaterThan(1);
    const boxes = labels.map(labelBox);
    for (const box of boxes) {
      expect(box.left).toBeGreaterThanOrEqual(0);
      expect(box.right).toBeLessThanOrEqual(120);
    }
    expect(screen.getByTestId("axis-tick-label-0")).toHaveAttribute("text-anchor", "start");
    const last = labels[labels.length - 1];
    expect(last.getAttribute("text-anchor")).toBe("end");
  });

  it("moves or hides the now label when it would touch a tick label", () => {
    const scale = createTimeScale({ range: { start: 0, end: 3_600_000 }, width: 600 });
    const { container } = render(<TimeAxis scale={scale} now={0} nowLabel="Now" testId="axis" />);
    const nowLabel = screen.queryByTestId("axis-now-label");
    if (nowLabel !== null) {
      const nowBox = labelBox(nowLabel);
      for (const el of tickLabels(container)) {
        const box = labelBox(el);
        expect(nowBox.right <= box.left || nowBox.left >= box.right).toBe(true);
      }
    }
    expect(screen.getByTestId("axis-now")).toBeInTheDocument();
  });
});
