import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";

import { expectNoAxeViolations } from "../../../../test/axe";
import ToastStack, { TOAST_DURATION_MS, type ToastItem } from "./ToastStack";

const item = (key: string, extra: Partial<ToastItem> = {}): ToastItem => ({ key, content: <span>{`toast ${key}`}</span>, ...extra });

describe("ToastStack", () => {
  afterEach(() => { vi.useRealTimers(); });

  it("draws every toast, oldest first, in a named live region", async () => {
    render(<ToastStack items={[item("a"), item("b")]} onDismiss={() => {}} closeLabel="Close" label="Notifications" testId="probe" />);
    const region = screen.getByRole("region", { name: "Notifications" });
    expect(region).toHaveAttribute("aria-live", "polite");
    expect(screen.getByTestId("probe-a")).toHaveTextContent("toast a");
    expect(region.textContent?.indexOf("toast a")).toBeLessThan(region.textContent?.indexOf("toast b") ?? -1);
    await expectNoAxeViolations(region);
  });

  it("draws only the newest `max`", () => {
    render(<ToastStack items={[item("a"), item("b"), item("c")]} max={2} onDismiss={() => {}} closeLabel="Close" label="Notifications" testId="probe" />);
    expect(screen.queryByTestId("probe-a")).toBeNull();
    expect(screen.getByTestId("probe-b")).toBeInTheDocument();
    expect(screen.getByTestId("probe-c")).toBeInTheDocument();
  });

  it("dismisses by its close button", () => {
    const onDismiss = vi.fn();
    render(<ToastStack items={[item("a")]} onDismiss={onDismiss} closeLabel="Close" label="Notifications" testId="probe" />);
    fireEvent.click(screen.getByTestId("probe-a-close"));
    expect(onDismiss).toHaveBeenCalledWith("a");
  });

  it("dismisses by its timer, 30 s by default, held while the pointer is on it", () => {
    vi.useFakeTimers();
    const onDismiss = vi.fn();
    render(<ToastStack items={[item("a")]} onDismiss={onDismiss} closeLabel="Close" label="Notifications" testId="probe" />);
    act(() => { vi.advanceTimersByTime(TOAST_DURATION_MS - 10_000); });
    fireEvent.mouseEnter(screen.getByTestId("probe-a"));
    act(() => { vi.advanceTimersByTime(60_000); });
    expect(onDismiss).not.toHaveBeenCalled();
    fireEvent.mouseLeave(screen.getByTestId("probe-a"));
    act(() => { vi.advanceTimersByTime(9_000); });
    expect(onDismiss).not.toHaveBeenCalled();
    act(() => { vi.advanceTimersByTime(1_100); });
    expect(onDismiss).toHaveBeenCalledWith("a");
  });

  it("stays until dismissed with a null duration", () => {
    vi.useFakeTimers();
    const onDismiss = vi.fn();
    render(<ToastStack items={[item("a", { duration: null })]} onDismiss={onDismiss} closeLabel="Close" label="Notifications" testId="probe" />);
    act(() => { vi.advanceTimersByTime(10 * TOAST_DURATION_MS); });
    expect(onDismiss).not.toHaveBeenCalled();
  });
});
