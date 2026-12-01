import { useId, useMemo, type ReactNode } from "react";
import Box from "@mui/material/Box";
import Paper from "@mui/material/Paper";
import Typography from "@mui/material/Typography";
import { useTheme, type Theme } from "@mui/material/styles";

import { visuallyHidden, type VisibleLabel } from "../../../components/a11y";
import { layoutDag, type DagEdge } from "./layout";

export type DagNode = {
  id: string;
  /** The node's first line: its key, a link to its page. */
  heading: ReactNode;
  /** Its name, as its owner wrote it (shown `dir="auto"`). */
  title: string;
  /** The bar at its start: a palette key (`success.main`, `text.disabled`). */
  tone: string;
  /** Its state, a badge. */
  badge?: ReactNode;
  /** A short line under it (why it waits, its latest run). */
  meta?: ReactNode;
  /** A control on the card (Start). */
  action?: ReactNode;
  /** Drawn dashed: it can't move yet. */
  waiting?: boolean;
};

export type DagCap = { title: ReactNode; caption?: ReactNode; waiting?: boolean };

export type DagGraphEdge = DagEdge & {
  /** Its dependency is met: drawn solid; otherwise dashed. */
  met: boolean;
};

export type DagGraphProps = {
  /** In the order to fill each column with (the given order is kept within a column). */
  nodes: readonly DagNode[];
  /** `to` depends on `from`: an arrow from `from` to `to`. */
  edges: readonly DagGraphEdge[];
  /** The nodes list's accessible name. */
  label: string;
  /** What a node depends on, read with it (`["A-1", "A-2"]` → "depends on A-1, A-2"); "" for none. */
  dependsText: (ids: string[]) => string;
  /** Said when there are no nodes. */
  emptyLabel: VisibleLabel;
  /** A cap before the roots (where the work starts) and after the sinks (where it ends). */
  start?: DagCap;
  end?: DagCap;
  /** The root's test id; `-node-<id>`, `-edge-<from>-<to>`, `-start`, `-end`, `-empty`. */
  testId: string;
};

const NODE_W = 204;
const NODE_H = 124;
const CAP_W = 136;
const COL_GAP = 48;
const ROW_GAP = 20;
const PAD = 12;

const paletteVar = (theme: Theme, key: string): string => {
  let node: unknown = theme.vars?.palette ?? theme.palette;
  for (const part of key.split(".")) node = node !== null && typeof node === "object" ? (node as Record<string, unknown>)[part] : undefined;
  return typeof node === "string" ? node : key;
};

/**
 * **A dependency graph, left to right** — each node a card in the column one past the deepest node it depends on
 * (`layoutDag`), an arrow from what it depends on drawn solid when that is met and dashed while it waits, optional caps
 * where the work starts and ends. The cards are HTML over an SVG of the edges, so a card's link and button are real
 * controls; the cards are a list in the given order, each read with what it depends on. The picture keeps left to
 * right in every language; the names read in their own direction. Wider than its frame, it scrolls.
 */
function DagGraph({ nodes, edges, label, dependsText, emptyLabel, start, end, testId }: DagGraphProps) {
  const theme = useTheme();
  const markerId = `${useId().replace(/:/g, "")}-arrow`;
  const ids = useMemo(() => nodes.map((node) => node.id), [nodes]);
  const layout = useMemo(() => layoutDag(ids, edges), [ids, edges]);
  if (nodes.length === 0) {
    return (
      <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-empty`}>
        {emptyLabel}
      </Typography>
    );
  }
  const offset = PAD + (start !== undefined ? CAP_W + COL_GAP : 0);
  const height = PAD * 2 + layout.rows * NODE_H + Math.max(0, layout.rows - 1) * ROW_GAP;
  const width = offset + layout.columns * NODE_W + Math.max(0, layout.columns - 1) * COL_GAP
    + (end !== undefined ? COL_GAP + CAP_W : 0) + PAD;
  const box = (id: string) => {
    const [col, row] = layout.at[id];
    return { x: offset + col * (NODE_W + COL_GAP), y: PAD + row * (NODE_H + ROW_GAP) };
  };
  const capY = height / 2;
  const endX = width - PAD - CAP_W;
  const met = paletteVar(theme, "text.secondary");
  const waits = paletteVar(theme, "text.disabled");
  const curve = (x1: number, y1: number, x2: number, y2: number) => {
    const bend = Math.max(24, (x2 - x1) / 2);
    return `M${x1},${y1} C${x1 + bend},${y1} ${x2 - bend},${y2} ${x2 - 2},${y2}`;
  };
  const depends = new Map(ids.map((id) => [id, edges.filter((e) => e.to === id && ids.includes(e.from)).map((e) => e.from)]));
  const shown = edges.filter((e) => e.from in layout.at && e.to in layout.at && e.from !== e.to);

  return (
    <Box sx={{ overflowX: "auto", maxWidth: "100%" }} data-testid={testId}>
      <Box dir="ltr" sx={{ position: "relative", width, height, minWidth: width }}>
        <Box component="svg" aria-hidden width={width} height={height} sx={{ position: "absolute", top: 0, insetInlineStart: 0 }}>
          <defs>
            <marker id={markerId} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M0,0 L10,5 L0,10 z" style={{ fill: met }} />
            </marker>
          </defs>
          {start !== undefined && layout.roots.map((id) => {
            const to = box(id);
            return (
              <path key={`start-${id}`} d={curve(PAD + CAP_W, capY, to.x, to.y + NODE_H / 2)} fill="none" strokeWidth={2}
                style={{ stroke: met }} markerEnd={`url(#${markerId})`} />
            );
          })}
          {shown.map((edge) => {
            const from = box(edge.from);
            const to = box(edge.to);
            return (
              <path
                key={`${edge.from}-${edge.to}`}
                d={curve(from.x + NODE_W, from.y + NODE_H / 2, to.x, to.y + NODE_H / 2)}
                fill="none"
                strokeWidth={2}
                strokeDasharray={edge.met ? undefined : "6 4"}
                style={{ stroke: edge.met ? met : waits }}
                markerEnd={`url(#${markerId})`}
                data-testid={`${testId}-edge-${edge.from}-${edge.to}`}
                data-met={edge.met ? "true" : "false"}
              />
            );
          })}
          {end !== undefined && layout.sinks.map((id) => {
            const from = box(id);
            return (
              <path key={`end-${id}`} d={curve(from.x + NODE_W, from.y + NODE_H / 2, endX, capY)} fill="none" strokeWidth={2}
                strokeDasharray={end.waiting ? "6 4" : undefined} style={{ stroke: end.waiting ? waits : met }}
                markerEnd={`url(#${markerId})`} />
            );
          })}
        </Box>
        {start !== undefined && <Cap cap={start} x={PAD} y={capY} testId={`${testId}-start`} />}
        {end !== undefined && <Cap cap={end} x={endX} y={capY} testId={`${testId}-end`} />}
        <Box component="ul" aria-label={label} sx={{ m: 0, p: 0, listStyle: "none" }}>
          {nodes.map((node) => {
            const { x, y } = box(node.id);
            const deps = dependsText(depends.get(node.id) ?? []);
            return (
              <Box component="li" key={node.id} sx={{ position: "absolute", top: y, insetInlineStart: x, width: NODE_W, height: NODE_H }}
                data-testid={`${testId}-node-${node.id}`}>
                <Paper
                  variant="outlined"
                  sx={{
                    height: "100%", boxSizing: "border-box", p: 1, paddingInlineStart: 1.5, display: "flex", flexDirection: "column", gap: 0.25,
                    borderInlineStartWidth: 6, borderInlineStartColor: paletteVar(theme, node.tone), borderStyle: node.waiting ? "dashed" : "solid",
                    borderInlineStartStyle: "solid", overflow: "hidden",
                  }}
                >
                  <Box sx={{ display: "flex", alignItems: "center", gap: 1, justifyContent: "space-between" }}>
                    <Typography variant="body2" sx={{ fontWeight: 700 }} component="span">{node.heading}</Typography>
                    {node.badge}
                  </Box>
                  <Typography variant="body2" dir="auto" noWrap title={node.title}>{node.title}</Typography>
                  {node.meta !== undefined && (
                    <Typography variant="caption" sx={{ color: "text.secondary" }} noWrap component="div">{node.meta}</Typography>
                  )}
                  {node.action !== undefined && <Box sx={{ mt: "auto" }}>{node.action}</Box>}
                  {deps !== "" && <Box component="span" sx={visuallyHidden}>{deps}</Box>}
                </Paper>
              </Box>
            );
          })}
        </Box>
      </Box>
    </Box>
  );
}

function Cap({ cap, x, y, testId }: { cap: DagCap; x: number; y: number; testId: string }) {
  return (
    <Paper
      variant="outlined"
      sx={{
        position: "absolute", top: y - 36, insetInlineStart: x, width: CAP_W, minHeight: 72, boxSizing: "border-box", p: 1,
        bgcolor: "background.default", borderStyle: cap.waiting ? "dashed" : "solid", borderRadius: 4, textAlign: "center",
        display: "flex", flexDirection: "column", justifyContent: "center",
      }}
      data-testid={testId}
    >
      <Typography variant="body2" sx={{ fontWeight: 600 }}>{cap.title}</Typography>
      {cap.caption !== undefined && <Typography variant="caption" sx={{ color: "text.secondary" }}>{cap.caption}</Typography>}
    </Paper>
  );
}

export default DagGraph;
