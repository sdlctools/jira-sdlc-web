import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";

import DurationText from "./DurationText";
import { formatDuration } from "./formatDuration";

describe("formatDuration", () => {
  it.each([
    [0, "0s"],
    [999, "0s"],
    [45_000, "45s"],
    [252_000, "4m 12s"],
    [3_780_000, "1h 03m"],
    [187_200_000, "2d 4h"],
    [-1, "0s"],
    [-90_000, "0s"],
  ])("formats %i ms as %s", (ms, expected) => {
    expect(formatDuration(ms)).toBe(expected);
  });
});

describe("DurationText", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows a finished span as a time element", () => {
    render(<DurationText start={1_000} end={253_000} testId="probe" />);
    const el = screen.getByTestId("probe");
    expect(el.tagName).toBe("TIME");
    expect(el).toHaveTextContent("4m 12s");
    expect(el).toHaveAttribute("dateTime", "PT252S");
    expect(vi.getTimerCount()).toBe(0);
  });

  it("shows a given now as is, without ticking", () => {
    render(<DurationText start={0} end={null} now={45_000} testId="probe" />);
    expect(screen.getByTestId("probe")).toHaveTextContent("45s");
    expect(vi.getTimerCount()).toBe(0);
  });

  it("counts up every second while running, and stops on unmount", () => {
    vi.setSystemTime(10_000);
    const { unmount } = render(<DurationText start={0} end={null} testId="probe" />);
    expect(screen.getByTestId("probe")).toHaveTextContent("10s");
    expect(vi.getTimerCount()).toBe(1);

    act(() => {
      vi.advanceTimersByTime(2_000);
    });
    expect(screen.getByTestId("probe")).toHaveTextContent("12s");

    unmount();
    expect(vi.getTimerCount()).toBe(0);
  });
});
