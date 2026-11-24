import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import Box from "@mui/material/Box";
import { useTheme } from "@mui/material/styles";

export type SplitPanesProps = {
  start: ReactNode;
  middle: ReactNode;
  end?: ReactNode;
  startWidth?: number;
  endWidth?: number;
  minWidth?: number;
  startSeparatorLabel: string;
  endSeparatorLabel: string;
  storageKey?: string;
  testId: string;
};

type StoredWidths = { start?: number; end?: number };

const readStored = (storageKey: string | undefined): StoredWidths => {
  if (storageKey === undefined) return {};
  try {
    const raw = localStorage.getItem(storageKey);
    if (raw === null) return {};
    const parsed = JSON.parse(raw) as StoredWidths;
    return {
      start: typeof parsed.start === "number" ? parsed.start : undefined,
      end: typeof parsed.end === "number" ? parsed.end : undefined,
    };
  } catch {
    return {};
  }
};

/**
 * **Resizable panes**: `start | middle | end` (two panes without `end`),
 * split by separators the reader drags or moves with the arrow keys (16 px,
 * 64 px with Shift). A separator is a `separator` reporting its pane's width
 * in px; logical layout, so `start` is on the right in RTL and the arrows
 * follow the visual side. Widths persist under `storageKey` when given.
 */
function SplitPanes({
  start,
  middle,
  end,
  startWidth = 280,
  endWidth = 380,
  minWidth = 160,
  startSeparatorLabel,
  endSeparatorLabel,
  storageKey,
  testId,
}: SplitPanesProps) {
  const theme = useTheme();
  const rtl = theme.direction === "rtl";
  const [widths, setWidths] = useState<{ start: number; end: number }>(() => {
    const stored = readStored(storageKey);
    return {
      start: Math.max(minWidth, stored.start ?? startWidth),
      end: Math.max(minWidth, stored.end ?? endWidth),
    };
  });
  const dragRef = useRef<{ which: "start" | "end"; x: number; width: number } | null>(null);

  useEffect(() => {
    if (storageKey === undefined) return;
    try {
      localStorage.setItem(storageKey, JSON.stringify({ start: widths.start, end: widths.end }));
    } catch {
      // Storage unavailable (private mode, quota): the panes still work.
    }
  }, [storageKey, widths]);

  const clamp = (value: number) => Math.max(minWidth, Math.round(value));

  /** The signed change for a visual movement: dragging or arrowing right by `delta` px. */
  const applyVisualDelta = (which: "start" | "end", delta: number) => {
    setWidths((prev) => {
      // LTR: start is on the left (right widens it), end on the right (right narrows it); RTL flips both.
      const factor = (which === "start" ? 1 : -1) * (rtl ? -1 : 1);
      return { ...prev, [which]: clamp(prev[which] + factor * delta) };
    });
  };

  const handleKeyDown = (which: "start" | "end") => (event: KeyboardEvent) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const step = (event.shiftKey ? 64 : 16) * (event.key === "ArrowRight" ? 1 : -1);
    applyVisualDelta(which, step);
  };

  const handlePointerDown = (which: "start" | "end") => (event: PointerEvent<HTMLDivElement>) => {
    dragRef.current = { which, x: event.clientX, width: widths[which] };
    if (typeof event.currentTarget.setPointerCapture === "function") {
      event.currentTarget.setPointerCapture(event.pointerId);
    }
  };

  const handlePointerMove = (event: PointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (drag === null) return;
    const factor = (drag.which === "start" ? 1 : -1) * (rtl ? -1 : 1);
    const next = clamp(drag.width + factor * (event.clientX - drag.x));
    setWidths((prev) => ({ ...prev, [drag.which]: next }));
  };

  const handlePointerUp = () => {
    dragRef.current = null;
  };

  const separator = (which: "start" | "end", label: string) => (
    <Box
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-valuenow={widths[which]}
      aria-valuemin={minWidth}
      tabIndex={0}
      data-testid={`${testId}-${which}-separator`}
      onKeyDown={handleKeyDown(which)}
      onPointerDown={handlePointerDown(which)}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      sx={(t) => ({
        flex: "none",
        width: 8,
        alignSelf: "stretch",
        cursor: "col-resize",
        touchAction: "none",
        bgcolor: "divider",
        "&:hover": { bgcolor: "action.hover" },
        "&:focus-visible": { ...t.mixins.focusRing },
      })}
    />
  );

  return (
    <Box data-testid={testId} sx={{ display: "flex", width: "100%", height: "100%", minHeight: 0, overflow: "hidden" }}>
      <Box data-testid={`${testId}-start`} sx={{ width: widths.start, flex: "none", minWidth, overflow: "auto" }}>
        {start}
      </Box>
      {separator("start", startSeparatorLabel)}
      <Box data-testid={`${testId}-middle`} sx={{ flex: "1 1 auto", minWidth, overflow: "auto" }}>
        {middle}
      </Box>
      {end !== undefined && (
        <>
          {separator("end", endSeparatorLabel)}
          <Box data-testid={`${testId}-end`} sx={{ width: widths.end, flex: "none", minWidth, overflow: "auto" }}>
            {end}
          </Box>
        </>
      )}
    </Box>
  );
}

export default SplitPanes;
