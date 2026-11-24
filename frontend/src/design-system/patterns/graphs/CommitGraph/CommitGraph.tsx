import { useId, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import Box from "@mui/material/Box";
import Paper from "@mui/material/Paper";
import Typography from "@mui/material/Typography";
import { useTheme, type Theme } from "@mui/material/styles";

import { visuallyHidden, type VisibleLabel } from "../../../components/a11y";
import { layoutCommitGraph, type CommitGraphLayoutOptions, type GraphCommit, type GraphNode } from "./layout";

export type CommitGraphProps = {
  /** Newest first, as `git log` gives them. */
  commits: readonly GraphCommit[];
  /** The trunk lane's name (the branch everything was merged into). */
  trunkLabel: string;
  /** Names the branch a merge merged in (see `layoutCommitGraph`). */
  branchName?: CommitGraphLayoutOptions["branchName"];
  /** Rows to spread the branches over, the trunk included. Default 6. */
  maxLanes?: number;
  /** The commits list's accessible name. */
  label: string;
  /** The heading over the graph. */
  title?: ReactNode;
  /** A line under it ("20 commits"). */
  caption?: ReactNode;
  /** How the keys work (↑ ↓ Home End), read with the list. */
  hint: VisibleLabel;
  /** The lanes legend's accessible name. */
  lanesLabel: string;
  /** Said when there are no commits. */
  emptyLabel: VisibleLabel;
  /** After a row's subject: badges ("Task merge", a key). */
  rowExtra?: (commit: GraphCommit) => ReactNode;
  /** The selected commit's details, under the graph. */
  details?: (commit: GraphCommit) => ReactNode;
  /** The selected commit (controlled); absent, the component keeps it, the newest first. */
  selected?: string;
  onSelect?: (id: string) => void;
  /** The graph's most height in px; past it, it scrolls. Default 560. */
  height?: number;
  /** The root's test id; `-row-<sha>`, `-lane-<id>`, `-details`, `-empty`, `-hint`. */
  testId: string;
};

const ROW = 40;
const GUTTER = 18;
const LANE = 22;
/** The lanes' colours by hue: the trunk's first, then the branches' cycle (`LANE_HUES`). */
const HUE_KEYS = ["primary.main", "secondary.main", "success.main", "info.main", "warning.main", "error.main"] as const;

const paletteVar = (theme: Theme, key: string): string => {
  let node: unknown = theme.vars?.palette ?? theme.palette;
  for (const part of key.split(".")) node = node !== null && typeof node === "object" ? (node as Record<string, unknown>)[part] : undefined;
  return typeof node === "string" ? node : key;
};

/**
 * **A git history as a lane graph** — one row per commit, newest at the
 * top: the rails and curved merge edges drawn in SVG at the start of the
 * rows, a dot per commit (a ring for a merge), the subject and short sha
 * beside it. Lanes come from the parent links (`layoutCommitGraph`): the
 * trunk walked first-parent, each merged branch on a lane of its own, named
 * by `branchName`. A row is a button; ↑ ↓ Home End move the selection inside
 * the list, and `details` shows the selected commit's. The graph keeps left
 * to right in every language (it is a picture of a history); subjects read
 * in their own direction. Ported from the GitHub Web Viewer's history panel.
 */
function CommitGraph({
  commits, trunkLabel, branchName, maxLanes, label, title, caption, hint, lanesLabel, emptyLabel,
  rowExtra, details, selected, onSelect, height = 560, testId,
}: CommitGraphProps) {
  const theme = useTheme();
  const hintId = `${useId()}-hint`;
  const layout = useMemo(
    () => layoutCommitGraph(commits, { trunkLabel, ...(branchName !== undefined ? { branchName } : {}), ...(maxLanes !== undefined ? { maxLanes } : {}) }),
    [commits, trunkLabel, branchName, maxLanes],
  );
  const [innerSelected, setInnerSelected] = useState<string | undefined>(undefined);
  const activeId = selected ?? innerSelected ?? commits[0]?.id;
  const activeIndex = Math.max(0, commits.findIndex((commit) => commit.id === activeId));
  const rows = useRef<(HTMLButtonElement | null)[]>([]);

  const laneIndex = new Map(layout.lanes.map((lane, index) => [lane.id, index]));
  const hueOf = new Map(layout.lanes.map((lane) => [lane.id, lane.hue]));
  const rowOf = new Map(layout.nodes.map((node, index) => [node.id, index]));
  const colour = (laneId: string) => paletteVar(theme, HUE_KEYS[(hueOf.get(laneId) ?? 0) % HUE_KEYS.length]);
  const x = (node: GraphNode) => GUTTER + (laneIndex.get(node.lane) ?? 0) * LANE;
  const y = (index: number) => ROW / 2 + index * ROW;
  const graphWidth = GUTTER + Math.max(layout.lanes.length, 1) * LANE;

  const select = (index: number, focus: boolean) => {
    const commit = commits[index];
    if (commit === undefined) return;
    if (selected === undefined) setInnerSelected(commit.id);
    onSelect?.(commit.id);
    if (focus) rows.current[index]?.focus();
  };
  const onKeyDown = (event: KeyboardEvent) => {
    const to = { ArrowDown: activeIndex + 1, ArrowUp: activeIndex - 1, Home: 0, End: commits.length - 1 }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    select(Math.min(Math.max(to, 0), commits.length - 1), true);
  };

  const activeCommit = commits[activeIndex];
  const tint = `color-mix(in srgb, ${paletteVar(theme, "primary.main")} 10%, transparent)`;
  const hoverTint = `color-mix(in srgb, ${paletteVar(theme, "primary.main")} 5%, transparent)`;

  return (
    <Paper variant="outlined" data-testid={testId} sx={{ overflow: "hidden" }}>
      {(title !== undefined || caption !== undefined) && (
        <Box sx={{ px: 2, py: 1.5, borderBottom: 1, borderColor: "divider" }}>
          {title !== undefined && <Typography variant="subtitle2" component="h2" sx={{ fontWeight: 700 }}>{title}</Typography>}
          {caption !== undefined && <Typography variant="caption" component="p" sx={{ color: "text.secondary" }}>{caption}</Typography>}
        </Box>
      )}
      {commits.length === 0 ? (
        <Typography data-testid={`${testId}-empty`} sx={{ p: 2, color: "text.secondary" }}>{emptyLabel}</Typography>
      ) : (
        <>
          <Box component="ul" aria-label={lanesLabel} data-testid={`${testId}-lanes`} sx={{ listStyle: "none", m: 0, px: 2, py: 1, display: "flex", flexWrap: "wrap", columnGap: 2, rowGap: 0.5, borderBottom: 1, borderColor: "divider" }}>
            {layout.lanes.map((lane) => (
              <Box component="li" key={lane.id} data-testid={`${testId}-lane-${lane.id}`} sx={{ display: "flex", alignItems: "center", gap: 0.75 }}>
                <svg width={10} height={10} aria-hidden="true"><circle cx={5} cy={5} r={4.5} style={{ fill: colour(lane.id) }} /></svg>
                <Typography variant="caption" dir="auto">{lane.label}</Typography>
              </Box>
            ))}
          </Box>
          <Box dir="ltr" sx={{ maxHeight: height, overflowY: "auto", position: "relative" }}>
            <svg aria-hidden="true" width={graphWidth} height={commits.length * ROW} style={{ position: "absolute", top: 0, insetInlineStart: 0, pointerEvents: "none" }}>
              {layout.nodes.flatMap((node, index) =>
                node.parents.map((parentId) => {
                  const parentIndex = rowOf.get(parentId);
                  if (parentIndex === undefined) return null;
                  const parent = layout.nodes[parentIndex];
                  const [x1, y1, x2, y2] = [x(node), y(index), x(parent), y(parentIndex)];
                  // A branch's rail is its own colour; the edge into a merge is the branch's.
                  const stroke = colour(node.lane === parent.lane || node.lane !== "trunk" ? node.lane : parent.lane);
                  const middle = (y1 + y2) / 2;
                  const d = x1 === x2 ? `M ${x1} ${y1} L ${x2} ${y2}` : `M ${x1} ${y1} C ${x1} ${middle}, ${x2} ${middle}, ${x2} ${y2}`;
                  return <path key={`${node.id}-${parentId}`} d={d} fill="none" strokeWidth={2} style={{ stroke }} />;
                }),
              )}
              {layout.nodes.map((node, index) => {
                const fill = colour(node.lane);
                const active = index === activeIndex;
                return (
                  <g key={node.id}>
                    {active && <circle cx={x(node)} cy={y(index)} r={10} fillOpacity={0.2} style={{ fill }} />}
                    <circle
                      cx={x(node)}
                      cy={y(index)}
                      r={node.merge ? 5 : 4.5}
                      strokeWidth={node.merge ? 3 : 2}
                      style={node.merge ? { fill: paletteVar(theme, "background.paper"), stroke: fill } : { fill, stroke: paletteVar(theme, "background.paper") }}
                    />
                  </g>
                );
              })}
            </svg>
            <Box id={hintId} data-testid={`${testId}-hint`} sx={visuallyHidden}>{hint}</Box>
            <Box component="ul" aria-label={label} aria-describedby={hintId} onKeyDown={onKeyDown} sx={{ listStyle: "none", m: 0, p: 0 }}>
              {commits.map((commit, index) => {
                const active = index === activeIndex;
                return (
                  <Box component="li" key={commit.id}>
                    <Box
                      component="button"
                      type="button"
                      ref={(element: HTMLButtonElement | null) => { rows.current[index] = element; }}
                      aria-pressed={active}
                      tabIndex={active ? 0 : -1}
                      onClick={() => select(index, false)}
                      data-testid={`${testId}-row-${commit.sha}`}
                      sx={{
                        display: "flex", alignItems: "center", gap: 1, width: "100%", minHeight: ROW,
                        paddingInlineStart: `${graphWidth + 8}px`, paddingInlineEnd: 2,
                        border: 0, borderBottom: 1, borderColor: "divider", font: "inherit", color: "text.primary",
                        textAlign: "start", cursor: "pointer", backgroundColor: active ? tint : "transparent",
                        "&:hover": { backgroundColor: active ? tint : hoverTint },
                        "&:focus-visible": { ...theme.mixins.focusRing, outlineOffset: -2 },
                      }}
                    >
                      <Typography variant="body2" noWrap dir="auto" sx={{ flexGrow: 1, minWidth: 0 }}>{commit.subject}</Typography>
                      {rowExtra?.(commit)}
                      <Typography variant="caption" sx={{ color: "text.secondary", fontFamily: theme.typography.fontFamilyMonospace ?? "monospace", flexShrink: 0 }}>
                        {commit.sha}
                      </Typography>
                    </Box>
                  </Box>
                );
              })}
            </Box>
          </Box>
          {details !== undefined && activeCommit !== undefined && (
            <Box data-testid={`${testId}-details`} sx={{ p: 2, borderTop: 1, borderColor: "divider" }}>{details(activeCommit)}</Box>
          )}
        </>
      )}
    </Paper>
  );
}

export default CommitGraph;
