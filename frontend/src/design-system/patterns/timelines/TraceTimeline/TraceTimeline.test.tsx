import { useEffect, useState } from "react";
import { describe, expect, it } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ThemeProvider, useColorScheme } from "@mui/material/styles";

import { buildTheme } from "../../../theme";
import { defaultTheme } from "../../../themes";
import AppThemeWithLang from "../../../../theme/AppThemeWithLang";
import { expectNoAxeViolations } from "../../../../test/axe";
import TraceTimeline, { type TraceNode } from "./TraceTimeline";

const MIN = 60_000;
const RANGE = { start: 0, end: 60 * MIN };

const NODES: TraceNode[] = [
  {
    id: "alpha",
    label: "Alpha",
    state: "done",
    bars: [{ id: "alpha-bar", start: 0, end: 20 * MIN, state: "done", label: "20m 0s" }],
    markers: [{ id: "m-review", at: 20 * MIN, state: "done", kind: "review", label: "Review passed" }],
    children: [
      {
        id: "alpha-1",
        label: "Alpha one",
        state: "running",
        bars: [{ id: "a1-bar", start: 0, end: null, state: "running", waits: [{ start: 5 * MIN, end: 8 * MIN }] }],
        markers: [{ id: "m-perm", at: 5 * MIN, state: "waiting", kind: "permission", label: "Permission asked" }],
        children: [
          { id: "alpha-1-x", label: "Alpha one x", state: "idle", bars: [], markers: [] },
        ],
      },
      {
        id: "alpha-2",
        label: "Alpha two",
        state: "failed",
        bars: [{ id: "a2-bar", start: 22 * MIN, end: 30 * MIN, state: "failed" }],
        markers: [
          { id: "m-approval", at: 30 * MIN, state: "done", kind: "approval", label: "Approved" },
          { id: "m-merge", at: 32 * MIN, state: "done", kind: "merge", label: "Merged" },
          { id: "m-other", at: 33 * MIN, state: "idle", kind: "other", label: "Note" },
        ],
      },
    ],
  },
  {
    id: "beta",
    label: "Beta",
    state: "waiting",
    bars: [{ id: "beta-bar", start: 10 * MIN, end: 15 * MIN, state: "waiting" }],
    markers: [],
    children: [{ id: "beta-1", label: "Beta one", state: "idle", bars: [], markers: [] }],
  },
];

const LABELS = { zoomIn: "Zoom in", zoomOut: "Zoom out", fit: "Fit", expandAll: "Expand all", collapseAll: "Collapse all" };

function DarkTrace() {
  const { setMode } = useColorScheme();
  useEffect(() => {
    setMode("dark");
  }, [setMode]);
  return (
    <TraceTimeline
      nodes={NODES}
      range={RANGE}
      now={40 * MIN}
      nowLabel="Now"
      expanded={new Set(["alpha"])}
      onExpandedChange={() => {}}
      selectedId={null}
      onSelect={() => {}}
      ariaLabel="Traces"
      hint="Arrow keys to move."
      labels={LABELS}
      testId="trace"
    />
  );
}

function Harness({ nodes = NODES, range = RANGE, rtl = false, gaps }: { nodes?: TraceNode[]; range?: { start: number; end: number }; rtl?: boolean; gaps?: readonly { start: number; end: number }[] }) {
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set(["alpha"]));
  const [selected, setSelected] = useState<string | null>(null);
  const tree = (
    <TraceTimeline
      nodes={nodes}
      range={range}
      now={40 * MIN}
      nowLabel="Now"
      gaps={gaps}
      expanded={expanded}
      onExpandedChange={(next) => setExpanded(next)}
      selectedId={selected}
      onSelect={setSelected}
      ariaLabel="Traces"
      hint="Arrow keys to move, plus and minus to zoom."
      labels={LABELS}
      testId="trace"
    />
  );
  if (!rtl) return tree;
  return <ThemeProvider theme={buildTheme(defaultTheme, "light", "rtl")}>{tree}</ThemeProvider>;
}

describe("TraceTimeline", () => {
  it("renders rows only for expanded nodes, with bars, waits and markers", async () => {
    render(<Harness />);
    expect(screen.getByRole("tree", { name: "Traces" })).toBeInTheDocument();
    expect(screen.getByTestId("trace-row-alpha")).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByTestId("trace-row-alpha-1")).toBeInTheDocument();
    expect(screen.queryByTestId("trace-row-alpha-1-x")).toBeNull();
    expect(screen.queryByTestId("trace-row-beta-1")).toBeNull();
    expect(screen.getByTestId("trace-bar-a1-bar")).toHaveAttribute("data-state", "running");
    expect(screen.getByTestId("trace-wait-a1-bar-0")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Review passed" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Permission asked" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Approved" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Merged" })).toBeInTheDocument();
    await expectNoAxeViolations(document.body);
  });

  it("selects by clicking a row and by clicking a bar", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByTestId("trace-row-beta"));
    expect(screen.getByTestId("trace-row-beta")).toHaveAttribute("aria-selected", "true");
    await user.click(screen.getByTestId("trace-bar-a2-bar"));
    expect(screen.getByTestId("trace-row-alpha-2")).toHaveAttribute("aria-selected", "true");
  });

  it("moves the selection with arrows, Home and End, expands and collapses", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const first = screen.getByTestId("trace-row-alpha");
    first.focus();
    await user.keyboard("{ArrowDown}");
    expect(screen.getByTestId("trace-row-alpha-1")).toHaveAttribute("aria-selected", "true");
    expect(document.activeElement).toBe(screen.getByTestId("trace-row-alpha-1"));
    await user.keyboard("{ArrowRight}");
    expect(screen.getByTestId("trace-row-alpha-1-x")).toBeInTheDocument();
    await user.keyboard("{ArrowLeft}");
    expect(screen.queryByTestId("trace-row-alpha-1-x")).toBeNull();
    await user.keyboard("{End}");
    expect(screen.getByTestId("trace-row-beta")).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{Home}");
    expect(screen.getByTestId("trace-row-alpha")).toHaveAttribute("aria-selected", "true");
  });

  it("expands all siblings with * and zooms with buttons and keys", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    screen.getByTestId("trace-row-alpha").focus();
    await user.keyboard("*");
    expect(screen.getByTestId("trace-row-beta-1")).toBeInTheDocument();
    const before = Number(screen.getByTestId("trace-bars").getAttribute("width"));
    await user.click(screen.getByRole("button", { name: "Zoom in" }));
    expect(Number(screen.getByTestId("trace-bars").getAttribute("width"))).toBeGreaterThan(before);
    await user.click(screen.getByRole("button", { name: "Fit" }));
    expect(Number(screen.getByTestId("trace-bars").getAttribute("width"))).toBe(before);
    screen.getByTestId("trace-row-alpha").focus();
    await user.keyboard("+");
    expect(Number(screen.getByTestId("trace-bars").getAttribute("width"))).toBeGreaterThan(before);
    await user.keyboard("0");
    expect(Number(screen.getByTestId("trace-bars").getAttribute("width"))).toBe(before);
  });

  it("draws a bar label only when it fits with padding and clear of markers on its row", () => {
    const wide: TraceNode[] = [
      { id: "a", label: "A", state: "done", bars: [{ id: "a-bar", start: 0, end: 20 * MIN, state: "done", label: "20m 0s" }], markers: [] },
    ];
    const { unmount } = render(<Harness nodes={wide} gaps={[]} />);
    expect(screen.getByTestId("trace-bar-label-a-bar")).toHaveTextContent("20m 0s");
    unmount();

    // 4 minutes at fit width is ~48px: the old 6px-per-char + 10 rule drew
    // the label, but it does not fit with padding, so it is left out.
    const narrow: TraceNode[] = [
      { id: "a", label: "A", state: "done", bars: [{ id: "a-bar", start: 0, end: 4 * MIN, state: "done", label: "20m 0s" }], markers: [] },
    ];
    const narrowRender = render(<Harness nodes={narrow} gaps={[]} />);
    expect(screen.queryByTestId("trace-bar-label-a-bar")).toBeNull();
    narrowRender.unmount();

    // A marker at the label's centre covers it, so the label is left out.
    const covered: TraceNode[] = [
      {
        id: "a",
        label: "A",
        state: "done",
        bars: [{ id: "a-bar", start: 0, end: 20 * MIN, state: "done", label: "20m 0s" }],
        markers: [{ id: "m-mid", at: 10 * MIN, state: "done", kind: "review", label: "Review passed" }],
      },
    ];
    render(<Harness nodes={covered} gaps={[]} />);
    expect(screen.queryByTestId("trace-bar-label-a-bar")).toBeNull();
  });

  it("compresses a long idle gap to gapWidth", () => {
    const nodes: TraceNode[] = [
      { id: "a", label: "A", state: "done", bars: [{ id: "a-bar", start: 0, end: 30 * MIN, state: "done" }], markers: [] },
      { id: "b", label: "B", state: "done", bars: [{ id: "b-bar", start: 30 * MIN + 8 * 60 * MIN, end: 60 * MIN + 8 * 60 * MIN, state: "done" }], markers: [] },
    ];
    render(<Harness nodes={nodes} range={{ start: 0, end: 9 * 60 * MIN }} />);
    expect(screen.getByTestId(`trace-axis-gap-${30 * MIN}`)).toBeInTheDocument();
    const barA = screen.getByTestId("trace-bar-a-bar");
    const barB = screen.getByTestId("trace-bar-b-bar");
    // Without compression B would start ~8.5x further right than A's width suggests.
    expect(Number(barB.getAttribute("x"))).toBeLessThan(Number(barA.getAttribute("width")) * 4 + 40);
  });

  it("fits to the bars area's width, not the whole component's", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const barsArea = screen.getByTestId("trace-bars-area");
    Object.defineProperty(barsArea, "clientWidth", { value: 930, configurable: true });
    Object.defineProperty(barsArea, "offsetWidth", { value: 930, configurable: true });
    Object.defineProperty(screen.getByTestId("trace"), "clientWidth", { value: 1406, configurable: true });
    await user.click(screen.getByRole("button", { name: "Fit" }));
    expect(screen.getByTestId("trace-bars")).toHaveAttribute("width", "930");
    expect(screen.getByTestId("trace-axis")).toHaveAttribute("width", "930");
  });

  it("re-fits on resize until the user zooms by hand", async () => {
    const user = userEvent.setup();
    let resize: (() => void) | undefined;
    const RealObserver = globalThis.ResizeObserver;
    globalThis.ResizeObserver = class {
      constructor(callback: () => void) {
        resize = callback;
      }
      observe() {}
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver;
    try {
      render(<Harness />);
      const barsArea = screen.getByTestId("trace-bars-area");
      Object.defineProperty(barsArea, "clientWidth", { value: 500, configurable: true });
      Object.defineProperty(barsArea, "offsetWidth", { value: 500, configurable: true });
      act(() => resize?.());
      expect(screen.getByTestId("trace-bars")).toHaveAttribute("width", "500");
      await user.click(screen.getByRole("button", { name: "Zoom in" }));
      const zoomed = screen.getByTestId("trace-bars").getAttribute("width");
      expect(Number(zoomed)).toBeGreaterThan(500);
      Object.defineProperty(barsArea, "clientWidth", { value: 300, configurable: true });
      Object.defineProperty(barsArea, "offsetWidth", { value: 300, configurable: true });
      act(() => resize?.());
      expect(screen.getByTestId("trace-bars")).toHaveAttribute("width", zoomed);
    } finally {
      globalThis.ResizeObserver = RealObserver;
    }
  });

  it("draws in CSS-variable colours under the app theme in dark mode", () => {
    render(
      <AppThemeWithLang>
        <DarkTrace />
      </AppThemeWithLang>,
    );
    const bar = screen.getByTestId("trace-bar-alpha-bar");
    expect(bar.style.fill).toContain("var(--mui-palette-");
    expect(bar.style.fillOpacity).toBe("0.85");
    const tickLabel = document.querySelector('[data-testid^="trace-axis-tick-label-"]');
    expect(tickLabel?.getAttribute("style")).toContain("var(--mui-palette-text-secondary");
    // No inline colorScheme: the app's CssBaseline covers scrollbars.
    expect(screen.getByTestId("trace-bars-area").style.colorScheme).toBe("");
  });

  it("keeps the time under the pointer on Ctrl+wheel and prevents the page zoom", () => {
    render(<Harness />);
    const barsArea = screen.getByTestId("trace-bars-area");
    barsArea.scrollLeft = 100;
    const event = new WheelEvent("wheel", { ctrlKey: true, deltaY: -120, cancelable: true, bubbles: true, clientX: 180 });
    act(() => {
      barsArea.dispatchEvent(event);
    });
    expect(event.defaultPrevented).toBe(true);
    expect(screen.getByTestId("trace-bars")).toHaveAttribute("width", "792");
    // Time at 180+100 px of 720 over 60 min, kept at 180 after zooming to 792.
    expect(barsArea.scrollLeft).toBeCloseTo(128, 0);
  });

  it("does not handle Ctrl+plus (the browser's zoom)", () => {
    render(<Harness />);
    const row = screen.getByTestId("trace-row-alpha");
    row.focus();
    fireEvent.keyDown(row, { key: "+", ctrlKey: true });
    expect(screen.getByTestId("trace-bars")).toHaveAttribute("width", "720");
    expect(screen.getByTestId("trace-row-alpha")).toHaveAttribute("aria-selected", "false");
  });

  it("goes to the first child with Right on an expanded branch and to the parent with Left on a leaf", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    screen.getByTestId("trace-row-alpha").focus();
    await user.keyboard("{ArrowRight}");
    expect(screen.getByTestId("trace-row-alpha-1")).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{ArrowRight}");
    expect(screen.getByTestId("trace-row-alpha-1-x")).toBeInTheDocument();
    await user.keyboard("{ArrowDown}");
    expect(screen.getByTestId("trace-row-alpha-1-x")).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{ArrowLeft}");
    expect(screen.getByTestId("trace-row-alpha-1")).toHaveAttribute("aria-selected", "true");
  });

  it("uses the gaps prop instead of computing gaps from the bars", () => {
    const nodes: TraceNode[] = [
      { id: "a", label: "A", state: "done", bars: [{ id: "a-bar", start: 0, end: 30 * MIN, state: "done" }], markers: [] },
      { id: "b", label: "B", state: "done", bars: [{ id: "b-bar", start: 30 * MIN + 8 * 60 * MIN, end: 60 * MIN + 8 * 60 * MIN, state: "done" }], markers: [] },
    ];
    render(<Harness nodes={nodes} range={{ start: 0, end: 9 * 60 * MIN }} gaps={[]} />);
    expect(screen.queryByTestId(`trace-axis-gap-${30 * MIN}`)).toBeNull();
  });

  it("renders in RTL with time running from the start side", () => {
    render(<Harness rtl />);
    expect(screen.getByRole("tree", { name: "Traces" })).toBeInTheDocument();
    const bar = screen.getByTestId("trace-bar-alpha-bar");
    const svgWidth = Number(screen.getByTestId("trace-bars").getAttribute("width"));
    // The earliest bar hugs the inline-start side (the right in RTL).
    expect(Number(bar.getAttribute("x")) + Number(bar.getAttribute("width"))).toBeGreaterThan(svgWidth / 2);
  });
});
