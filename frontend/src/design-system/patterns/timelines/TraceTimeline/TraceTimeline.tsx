import { useCallback, useEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { alpha, useTheme, type Theme } from "@mui/material/styles";
import AddRounded from "@mui/icons-material/AddRounded";
import FitScreenRounded from "@mui/icons-material/FitScreenRounded";
import KeyboardArrowRightRounded from "@mui/icons-material/KeyboardArrowRightRounded";
import RemoveRounded from "@mui/icons-material/RemoveRounded";
import UnfoldLessRounded from "@mui/icons-material/UnfoldLessRounded";
import UnfoldMoreRounded from "@mui/icons-material/UnfoldMoreRounded";

import { visuallyHidden } from "../../../components/a11y";
import { STATE_PALETTE, type StateBadgeState } from "../../../components/feedback";
import { IconAction } from "../../../components/toolbars";
import TimeAxis from "../TimeAxis/TimeAxis";
import { createTimeScale, findIdleGaps, type TimeInterval } from "../TimeAxis/timeScale";

/**
 * A palette colour as the scheme in use has it: under the app's
 * CSS-variable theme `theme.palette` always holds the light values, so
 * SVG colours must come from `theme.vars` (a `var()` only resolves in
 * `style`, never in a presentation attribute).
 */
const paletteVar = (theme: Theme, key: string): string => {
  let node: unknown = theme.vars?.palette ?? theme.palette;
  for (const part of key.split(".")) {
    if (node !== null && typeof node === "object") node = (node as Record<string, unknown>)[part];
    else return key;
  }
  return typeof node === "string" ? node : key;
};

/** A palette colour at `opacity`: the vars channel form under CSS variables, `alpha()` over the value otherwise. */
const paletteTint = (theme: Theme, key: string, opacity: number): string => {
  if (theme.vars?.palette !== undefined) {
    const parts = key.split(".");
    let node: unknown = theme.vars.palette;
    for (const part of parts.slice(0, -1)) {
      if (node !== null && typeof node === "object") node = (node as Record<string, unknown>)[part];
    }
    const channel =
      node !== null && typeof node === "object" ? (node as Record<string, unknown>)[`${parts[parts.length - 1]}Channel`] : undefined;
    if (typeof channel === "string") return `color-mix(in srgb, ${paletteVar(theme, key)} ${opacity * 100}%, transparent)`;
  }
  return alpha(paletteVar(theme, key), opacity);
};

export type { TimeInterval };

export type TraceBar = {
  id: string;
  start: number;
  end: number | null;
  state: StateBadgeState;
  label?: string;
  waits?: readonly TimeInterval[];
};

export type TraceMarker = {
  id: string;
  at: number;
  state: StateBadgeState;
  kind: "review" | "approval" | "merge" | "permission" | "other";
  label: string;
};

export type TraceNode = {
  id: string;
  label: ReactNode;
  meta?: ReactNode;
  state: StateBadgeState;
  bars: readonly TraceBar[];
  markers: readonly TraceMarker[];
  children?: readonly TraceNode[];
};

export type TraceTimelineProps = {
  nodes: readonly TraceNode[];
  range: TimeInterval;
  now?: number | null;
  nowLabel?: string;
  /** Idle gaps to compress, computed by the caller once; absent, they are computed from the bars. */
  gaps?: readonly TimeInterval[];
  minGapMs?: number;
  expanded: ReadonlySet<string>;
  onExpandedChange: (next: Set<string>) => void;
  selectedId: string | null;
  onSelect: (id: string) => void;
  ariaLabel: string;
  hint: string;
  labels: { zoomIn: string; zoomOut: string; fit: string; expandAll: string; collapseAll: string };
  rowHeight?: number;
  testId: string;
};

type FlatNode = { node: TraceNode; depth: number; parentId: string | undefined };

const flatten = (nodes: readonly TraceNode[], expanded: ReadonlySet<string>): FlatNode[] => {
  const out: FlatNode[] = [];
  const walk = (level: readonly TraceNode[], depth: number, parentId: string | undefined) => {
    for (const node of level) {
      out.push({ node, depth, parentId });
      if (node.children !== undefined && expanded.has(node.id)) walk(node.children, depth + 1, node.id);
    }
  };
  walk(nodes, 0, undefined);
  return out;
};

const allBranchIds = (nodes: readonly TraceNode[]): string[] => {
  const out: string[] = [];
  const walk = (level: readonly TraceNode[]) => {
    for (const node of level) {
      if (node.children !== undefined) {
        out.push(node.id);
        walk(node.children);
      }
    }
  };
  walk(nodes);
  return out;
};

const findSiblings = (nodes: readonly TraceNode[], id: string): readonly TraceNode[] => {
  for (const node of nodes) {
    if (node.id === id) return nodes;
    if (node.children !== undefined) {
      const found = findSiblings(node.children, id);
      if (found.length > 0 && found.some((n) => n.id === id)) return found;
      // Search deeper only when the target lives in that subtree.
      const contains = (level: readonly TraceNode[]): boolean =>
        level.some((n) => n.id === id || (n.children !== undefined && contains(n.children)));
      if (contains(node.children)) return findSiblings(node.children, id);
    }
  }
  return [];
};

function TraceTimeline({
  nodes,
  range,
  now = null,
  nowLabel,
  gaps: gapsProp,
  minGapMs = 600_000,
  expanded,
  onExpandedChange,
  selectedId,
  onSelect,
  ariaLabel,
  hint,
  labels,
  rowHeight = 28,
  testId,
}: TraceTimelineProps) {
  const theme = useTheme();
  const rtl = theme.direction === "rtl";
  const uid = useId().replace(/[^a-zA-Z0-9]/g, "");
  const hintId = `${uid}-hint`;
  const barsAreaRef = useRef<HTMLDivElement | null>(null);
  const rowRefs = useRef(new Map<string, HTMLElement>());
  const [fitWidth, setFitWidth] = useState(720);
  const [zoomWidth, setZoomWidth] = useState<number | null>(null);
  const zoomWidthRef = useRef<number | null>(null);

  // Fit is the bars area's own visible width (its clientWidth, less the
  // scrollbar gutter its offsetWidth reveals) — never the whole
  // component's, which includes the tree column.
  const measureFit = useCallback(() => {
    const el = barsAreaRef.current;
    if (el === null) return;
    const gutter = Math.max(0, el.offsetWidth - el.clientWidth);
    const next = el.clientWidth - gutter;
    if (next > 0) setFitWidth((prev) => (prev === next ? prev : next));
  }, []);

  useEffect(() => {
    measureFit();
    const el = barsAreaRef.current;
    if (el === null || typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(() => {
      if (zoomWidthRef.current === null) measureFit();
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [measureFit]);

  const visible = useMemo(() => flatten(nodes, expanded), [nodes, expanded]);
  const width = zoomWidth ?? fitWidth;
  const gaps = useMemo(() => {
    if (gapsProp !== undefined) return gapsProp;
    const intervals: TimeInterval[] = [];
    const walk = (level: readonly TraceNode[]) => {
      for (const node of level) {
        // Running bars count as ending at the range end here, so the
        // gaps do not open and close as `now` moves during replay.
        for (const bar of node.bars) intervals.push({ start: bar.start, end: bar.end ?? range.end });
        if (node.children !== undefined) walk(node.children);
      }
    };
    walk(nodes);
    return findIdleGaps(intervals, range, minGapMs);
  }, [gapsProp, nodes, range, minGapMs]);

  const scale = useMemo(
    () => createTimeScale({ range, width, gaps, gapWidth: 28 }),
    [range, width, gaps],
  );
  const mx = (t: number) => (rtl ? width - scale.x(t) : scale.x(t));
  const treeWidth = 240;
  const totalHeight = Math.max(visible.length, 1) * rowHeight;
  const tabStop = selectedId !== null && visible.some((v) => v.node.id === selectedId) ? selectedId : visible[0]?.node.id;

  const toggle = (id: string) => {
    const next = new Set(expanded);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    onExpandedChange(next);
  };

  const focusAndSelect = (entry: FlatNode | undefined) => {
    if (entry === undefined) return;
    onSelect(entry.node.id);
    rowRefs.current.get(entry.node.id)?.focus();
  };

  const zoomBy = (factor: number) => {
    const next = Math.min(10_000, Math.max(200, Math.round(width * factor)));
    zoomWidthRef.current = next;
    setZoomWidth(next);
  };
  const fit = () => {
    zoomWidthRef.current = null;
    setZoomWidth(null);
    measureFit();
  };

  // Ctrl/⌘ + wheel zooms around the pointer. React's onWheel is
  // passive, so this is a native listener that can preventDefault.
  const scaleRef = useRef(scale);
  const pendingScrollRef = useRef<{ t: number; pointer: number } | null>(null);
  useEffect(() => {
    scaleRef.current = scale;
  }, [scale]);

  useEffect(() => {
    const pending = pendingScrollRef.current;
    const el = barsAreaRef.current;
    if (pending === null || el === null) return;
    pendingScrollRef.current = null;
    el.scrollLeft = (rtl ? width - scale.x(pending.t) : scale.x(pending.t)) - pending.pointer;
  }, [width, scale, rtl]);

  useEffect(() => {
    const el = barsAreaRef.current;
    if (el === null) return undefined;
    const onWheelNative = (event: WheelEvent) => {
      if (!event.ctrlKey && !event.metaKey) return;
      event.preventDefault();
      const currentScale = scaleRef.current;
      const pointer = event.clientX - el.getBoundingClientRect().left;
      const physical = pointer + el.scrollLeft;
      const logical = rtl ? currentScale.width - physical : physical;
      const t = currentScale.invert(logical);
      const next = Math.min(10_000, Math.max(200, Math.round(currentScale.width * (event.deltaY < 0 ? 1.1 : 0.9))));
      pendingScrollRef.current = { t, pointer };
      zoomWidthRef.current = next;
      setZoomWidth(next);
    };
    el.addEventListener("wheel", onWheelNative, { passive: false });
    return () => el.removeEventListener("wheel", onWheelNative);
  }, [rtl]);

  const onKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    // Browser shortcuts (zoom, tabs) are not the tree's to swallow.
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const targetId = visible.find((v) => rowRefs.current.get(v.node.id) === event.target)?.node.id;
    const currentId = targetId ?? selectedId ?? visible[0]?.node.id;
    if (currentId === undefined) return;
    const index = visible.findIndex((v) => v.node.id === currentId);
    if (index < 0) return;
    const entry = visible[index];
    const { node } = entry;
    const branch = node.children !== undefined;
    const inward = rtl ? "ArrowLeft" : "ArrowRight";
    const outward = rtl ? "ArrowRight" : "ArrowLeft";
    let handled = true;
    if (event.key === "ArrowDown") focusAndSelect(visible[index + 1]);
    else if (event.key === "ArrowUp") focusAndSelect(visible[index - 1]);
    else if (event.key === "Home") focusAndSelect(visible[0]);
    else if (event.key === "End") focusAndSelect(visible[visible.length - 1]);
    else if (event.key === inward) {
      if (branch && !expanded.has(node.id)) toggle(node.id);
      else if (branch) focusAndSelect(visible[index + 1]?.parentId === node.id ? visible[index + 1] : undefined);
    } else if (event.key === outward) {
      if (branch && expanded.has(node.id)) toggle(node.id);
      else focusAndSelect(visible.find((v) => v.node.id === entry.parentId));
    } else if (event.key === "*") {
      const siblings = findSiblings(nodes, node.id);
      const next = new Set(expanded);
      for (const sibling of siblings) if (sibling.children !== undefined) next.add(sibling.id);
      onExpandedChange(next);
    } else if (event.key === "+" || event.key === "=") zoomBy(1.25);
    else if (event.key === "-") zoomBy(0.8);
    else if (event.key === "0") fit();
    else if (event.key === "Enter" || event.key === " ") onSelect(node.id);
    else handled = false;
    if (handled) event.preventDefault();
  };

  const markerShape = (marker: TraceMarker, cx: number, cy: number) => {
    const style = { fill: paletteVar(theme, STATE_PALETTE[marker.state]), fillOpacity: 0.95 };
    const s = 6;
    if (marker.kind === "review")
      return <polygon points={`${cx},${cy - s} ${cx + s},${cy} ${cx},${cy + s} ${cx - s},${cy}`} style={style} />;
    if (marker.kind === "merge")
      return <polygon points={`${cx},${cy - s} ${cx + s},${cy + s} ${cx - s},${cy + s}`} style={style} />;
    if (marker.kind === "permission") return <rect x={cx - 5} y={cy - 5} width={10} height={10} style={style} />;
    return <circle cx={cx} cy={cy} r={marker.kind === "approval" ? 5 : 4} style={style} />;
  };

  return (
    <Box data-testid={testId} sx={{ display: "flex", flexDirection: "column", minWidth: 0 }}>
      <Box id={hintId} data-testid={`${testId}-hint`} sx={visuallyHidden}>
        {hint}
      </Box>
      <Stack direction="row" sx={{ gap: 0.5, alignItems: "center", pb: 0.5 }}>
        <IconAction label={labels.zoomIn} onClick={() => zoomBy(1.25)} testId={`${testId}-zoom-in`}>
          <AddRounded fontSize="small" />
        </IconAction>
        <IconAction label={labels.zoomOut} onClick={() => zoomBy(0.8)} testId={`${testId}-zoom-out`}>
          <RemoveRounded fontSize="small" />
        </IconAction>
        <IconAction label={labels.fit} onClick={fit} testId={`${testId}-fit`}>
          <FitScreenRounded fontSize="small" />
        </IconAction>
        <IconAction
          label={labels.expandAll}
          onClick={() => onExpandedChange(new Set(allBranchIds(nodes)))}
          testId={`${testId}-expand-all`}
        >
          <UnfoldMoreRounded fontSize="small" />
        </IconAction>
        <IconAction label={labels.collapseAll} onClick={() => onExpandedChange(new Set())} testId={`${testId}-collapse-all`}>
          <UnfoldLessRounded fontSize="small" />
        </IconAction>
      </Stack>
      <Box sx={{ display: "flex", border: 1, borderColor: "divider", borderRadius: 1, minWidth: 0, overflow: "hidden" }}>
          <Box
            role="tree"
            aria-label={ariaLabel}
            aria-describedby={hintId}
            onKeyDown={onKeyDown}
            data-testid={`${testId}-tree`}
            sx={{
              width: treeWidth,
              flexShrink: 0,
              bgcolor: "background.paper",
              borderInlineEnd: 1,
              borderColor: "divider",
            }}
          >
            <Box sx={{ height: 28 }} />
            {visible.map(({ node, depth }) => {
              const branch = node.children !== undefined;
              const isOpen = branch && expanded.has(node.id);
              const selected = selectedId === node.id;
              return (
                <Box
                  key={node.id}
                  ref={(el: HTMLElement | null) => {
                    if (el === null) rowRefs.current.delete(node.id);
                    else rowRefs.current.set(node.id, el);
                  }}
                  role="treeitem"
                  aria-level={depth + 1}
                  aria-expanded={branch ? isOpen : undefined}
                  aria-selected={selected}
                  tabIndex={tabStop === node.id ? 0 : -1}
                  data-testid={`${testId}-row-${node.id}`}
                  data-state={node.state}
                  onClick={() => onSelect(node.id)}
                  sx={{
                    display: "flex",
                    alignItems: "center",
                    gap: 0.5,
                    height: rowHeight,
                    paddingInlineStart: `${8 + depth * 16}px`,
                    paddingInlineEnd: 1,
                    cursor: "pointer",
                    bgcolor: selected ? paletteTint(theme, "primary.main", 0.12) : undefined,
                    "&:focus-visible": { ...theme.mixins.focusRing },
                  }}
                >
                  {branch ? (
                    <Box
                      component="span"
                      data-testid={`${testId}-toggle-${node.id}`}
                      onClick={(e: { stopPropagation: () => void }) => {
                        e.stopPropagation();
                        toggle(node.id);
                      }}
                      sx={{
                        display: "inline-flex",
                        p: 0,
                        color: "text.secondary",
                        cursor: "pointer",
                      }}
                    >
                      <KeyboardArrowRightRounded
                        fontSize="small"
                        style={{
                          transform: isOpen ? "rotate(90deg)" : rtl ? "scaleX(-1)" : "none",
                          transition: theme.transitions.create("transform"),
                        }}
                      />
                    </Box>
                  ) : (
                    <Box component="span" sx={{ width: 20, flexShrink: 0 }} />
                  )}
                  <Typography component="span" variant="body2" noWrap sx={{ minWidth: 0 }}>
                    {node.label}
                  </Typography>
                  {node.meta !== undefined && (
                    <Box component="span" sx={{ flexShrink: 0 }}>
                      {node.meta}
                    </Box>
                  )}
                </Box>
              );
            })}
          </Box>
          <Box
            ref={barsAreaRef}
            data-testid={`${testId}-bars-area`}
            sx={{ flex: 1, minWidth: 0, overflowX: "auto", overflowY: "hidden" }}
          >
          <Box dir="ltr" sx={{ width, flexShrink: 0 }}>
            <TimeAxis scale={scale} now={now} nowLabel={nowLabel} testId={`${testId}-axis`} />
            <svg
              data-testid={`${testId}-bars`}
              width={width}
              height={totalHeight}
              viewBox={`0 0 ${width} ${totalHeight}`}
              style={{ display: "block" }}
            >
              <defs>
                <pattern id={`${uid}-hatch`} width={6} height={6} patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                  <rect width={6} height={6} fill="transparent" />
                  <line
                    x1={0}
                    y1={0}
                    x2={0}
                    y2={6}
                    style={{ stroke: paletteVar(theme, "text.primary") }}
                    strokeWidth={2}
                    opacity={0.45}
                  />
                </pattern>
              </defs>
              {visible.map(({ node }, rowIndex) => {
                const y = rowIndex * rowHeight;
                const cy = y + rowHeight / 2;
                const selected = selectedId === node.id;
                return (
                  <g key={node.id}>
                    <rect
                      x={0}
                      y={y}
                      width={width}
                      height={rowHeight}
                      style={{ fill: paletteVar(theme, "primary.main"), fillOpacity: selected ? 0.08 : 0 }}
                      onClick={() => onSelect(node.id)}
                    />
                    <line x1={0} x2={width} y1={y + rowHeight} y2={y + rowHeight} style={{ stroke: paletteVar(theme, "divider") }} strokeWidth={1} />
                    {node.bars.map((bar) => {
                      const effectiveEnd = bar.end ?? now ?? range.end;
                      const a = mx(bar.start);
                      const b = mx(Math.min(effectiveEnd, range.end));
                      const rectX = Math.min(a, b);
                      const rectW = Math.max(2, Math.abs(b - a));
                      const color = paletteVar(theme, STATE_PALETTE[bar.state]);
                      const contrastColor = STATE_PALETTE[bar.state].endsWith(".main")
                        ? paletteVar(theme, STATE_PALETTE[bar.state].replace(/\.main$/, ".contrastText"))
                        : paletteVar(theme, "background.paper");
                      // Draw the duration only when it fits inside the bar
                      // with padding and clear of every marker on this row;
                      // otherwise it would clip or be covered by a marker.
                      const labelWidth = bar.label === undefined ? 0 : bar.label.length * 6;
                      const labelCentre = rectX + rectW / 2;
                      const showLabel =
                        bar.label !== undefined &&
                        rectW >= labelWidth + 16 &&
                        !node.markers.some((marker) => {
                          const markerX = mx(marker.at);
                          return markerX + 8 >= labelCentre - labelWidth / 2 && markerX - 8 <= labelCentre + labelWidth / 2;
                        });
                      return (
                        <g key={bar.id}>
                          <rect
                            data-testid={`${testId}-bar-${bar.id}`}
                            data-state={bar.state}
                            x={rectX}
                            y={y + 4}
                            width={rectW}
                            height={rowHeight - 8}
                            rx={4}
                            onClick={() => onSelect(node.id)}
                            style={{ fill: color, fillOpacity: 0.85, transition: theme.transitions.create(["width", "x"]), cursor: "pointer" }}
                          />
                          {(bar.waits ?? []).map((wait, waitIndex) => {
                            const wa = mx(wait.start);
                            const wb = mx(Math.min(wait.end, range.end));
                            return (
                              <rect
                                key={`${bar.id}-wait-${waitIndex}`}
                                data-testid={`${testId}-wait-${bar.id}-${waitIndex}`}
                                x={Math.min(wa, wb)}
                                y={y + 4}
                                width={Math.max(1, Math.abs(wb - wa))}
                                height={rowHeight - 8}
                                rx={4}
                                fill={`url(#${uid}-hatch)`}
                                pointerEvents="none"
                              />
                            );
                          })}
                          {showLabel && bar.label !== undefined && (
                            <text
                              data-testid={`${testId}-bar-label-${bar.id}`}
                              x={rectX + rectW / 2}
                              y={cy}
                              textAnchor="middle"
                              dominantBaseline="middle"
                              fontSize={10}
                              style={{ fill: contrastColor }}
                              pointerEvents="none"
                            >
                              {bar.label}
                            </text>
                          )}
                        </g>
                      );
                    })}
                    {node.markers.map((marker) => (
                      <g
                        key={marker.id}
                        data-testid={`${testId}-marker-${marker.id}`}
                        data-state={marker.state}
                        role="img"
                        aria-label={marker.label}
                        onClick={() => onSelect(node.id)}
                        style={{ cursor: "pointer" }}
                      >
                        <title>{marker.label}</title>
                        {markerShape(marker, mx(marker.at), cy)}
                      </g>
                    ))}
                    {now !== null && now >= range.start && now <= range.end && (
                      <line x1={mx(now)} x2={mx(now)} y1={y} y2={y + rowHeight} style={{ stroke: paletteVar(theme, "error.main") }} strokeWidth={1} pointerEvents="none" />
                    )}
                  </g>
                );
              })}
            </svg>
          </Box>
          </Box>
      </Box>
    </Box>
  );
}

export default TraceTimeline;
