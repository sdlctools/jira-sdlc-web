import { describe, expect, it, vi, afterEach } from "vitest";
import { act, fireEvent, render, renderHook, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import ReplayControls from "./ReplayControls";
import useReplayClock from "./useReplayClock";

const RANGE = { start: 0, end: 60_000 };
const LABELS = { play: "Play", pause: "Pause", speed: "Speed", position: "Position", toStart: "To start", toEnd: "To end" };

afterEach(() => {
  vi.useRealTimers();
});

describe("useReplayClock", () => {
  it("advances by speed times elapsed and stops at the end", () => {
    vi.useFakeTimers();
    const onChange = vi.fn();
    const onPlayingChange = vi.fn();
    let value = 0;
    onChange.mockImplementation((t: number) => {
      value = t;
    });
    const { rerender } = renderHook(() =>
      useReplayClock({ range: RANGE, value, onChange, playing: true, onPlayingChange, speed: 10 }),
    );
    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(value).toBeGreaterThan(0);
    // Jump near the end, then run past it.
    value = 59_500;
    rerender();
    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(onChange).toHaveBeenCalledWith(60_000);
    expect(onPlayingChange).toHaveBeenCalledWith(false);
  });

  it("keeps its own clock while the parent renders slowly", () => {
    vi.useFakeTimers();
    const emitted: number[] = [];
    // The parent never feeds the value back (a slow render): the clock
    // must still advance by the full elapsed time, not one tick's worth.
    renderHook(() =>
      useReplayClock({ range: RANGE, value: 0, onChange: (t: number) => emitted.push(t), playing: true, onPlayingChange: vi.fn(), speed: 10 }),
    );
    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(emitted[emitted.length - 1]).toBeGreaterThanOrEqual(9_000);
  });

  it("rewinds to the start when play is pressed at the end", () => {
    vi.useFakeTimers();
    const onChange = vi.fn();
    renderHook(() =>
      useReplayClock({ range: RANGE, value: RANGE.end, onChange, playing: true, onPlayingChange: vi.fn(), speed: 1 }),
    );
    expect(onChange).toHaveBeenCalledWith(RANGE.start);
    act(() => {
      vi.advanceTimersByTime(200);
    });
    const last = onChange.mock.calls[onChange.mock.calls.length - 1][0] as number;
    expect(last).toBeLessThan(1_000);
  });

  it("runs no timer when not playing", () => {
    vi.useFakeTimers();
    const onChange = vi.fn();
    renderHook(() =>
      useReplayClock({ range: RANGE, value: 0, onChange, playing: false, onPlayingChange: vi.fn(), speed: 10 }),
    );
    act(() => {
      vi.advanceTimersByTime(5000);
    });
    expect(onChange).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe("ReplayControls", () => {
  it("plays, pauses, scrubs and jumps", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const onPlayingChange = vi.fn();
    render(
      <ReplayControls
        range={RANGE}
        value={10_000}
        onChange={onChange}
        playing={false}
        onPlayingChange={onPlayingChange}
        speed={10}
        onSpeedChange={vi.fn()}
        labels={LABELS}
        testId="replay"
      />,
    );
    await user.click(screen.getByRole("button", { name: "Play" }));
    expect(onPlayingChange).toHaveBeenCalledWith(true);
    await user.click(screen.getByRole("button", { name: "To end" }));
    expect(onChange).toHaveBeenCalledWith(60_000);
    await user.click(screen.getByRole("button", { name: "To start" }));
    expect(onChange).toHaveBeenCalledWith(0);
    expect(screen.getByTestId("replay-position-value").textContent).toMatch(/^\d{2}:\d{2}$/);
  });

  it("scrubs by a real step with the slider's arrow keys", () => {
    const onChange = vi.fn();
    render(
      <ReplayControls
        range={{ start: 0, end: 3_600_000 }}
        value={0}
        onChange={onChange}
        playing={false}
        onPlayingChange={vi.fn()}
        speed={1}
        onSpeedChange={vi.fn()}
        labels={LABELS}
        testId="replay"
      />,
    );
    const slider = screen.getByRole("slider");
    slider.focus();
    fireEvent.keyDown(slider, { key: "ArrowRight" });
    // range / 200 = 18 s, so the nice step is 30 s.
    expect(onChange).toHaveBeenCalledWith(30_000);
  });
});
