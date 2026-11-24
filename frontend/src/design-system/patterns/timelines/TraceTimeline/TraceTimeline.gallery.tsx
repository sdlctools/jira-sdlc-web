import type { GalleryModule } from "../../../gallery/types";
import WithState from "../../../gallery/WithState";
import type { PatternSectionId } from "../../sections";
import TraceTimeline, { type TraceNode } from "./TraceTimeline";

const MIN = 60_000;
const HOUR = 60 * MIN;
const LABELS = { zoomIn: "Zoom in", zoomOut: "Zoom out", fit: "Fit", expandAll: "Expand all", collapseAll: "Collapse all" };

const NODES: TraceNode[] = [
  {
    id: "build",
    label: "Build the thing",
    meta: "2 tries",
    state: "done",
    bars: [{ id: "build-bar", start: 0, end: 24 * MIN, state: "done", label: "24m 0s" }],
    markers: [{ id: "gm-review", at: 24 * MIN, state: "done", kind: "review", label: "Review passed" }],
    children: [
      {
        id: "build-1",
        label: "First try",
        state: "failed",
        bars: [{ id: "b1-bar", start: 0, end: 10 * MIN, state: "failed", label: "10m 0s" }],
        markers: [],
        children: [],
      },
      {
        id: "build-2",
        label: "Second try — ניסיון שני",
        state: "running",
        bars: [{ id: "b2-bar", start: 12 * MIN, end: null, state: "running", waits: [{ start: 16 * MIN, end: 20 * MIN }] }],
        markers: [
          { id: "gm-perm", at: 16 * MIN, state: "waiting", kind: "permission", label: "Permission asked" },
          { id: "gm-approval", at: 26 * MIN, state: "done", kind: "approval", label: "Approved" },
          { id: "gm-merge", at: 28 * MIN, state: "done", kind: "merge", label: "Merged" },
          { id: "gm-other", at: 29 * MIN, state: "idle", kind: "other", label: "Note" },
        ],
        children: [
          { id: "build-2-x", label: "Nested step", state: "idle", bars: [], markers: [] },
        ],
      },
    ],
  },
  {
    id: "ship",
    label: "Ship it",
    state: "waiting",
    bars: [{ id: "ship-bar", start: 9 * HOUR, end: 9 * HOUR + 10 * MIN, state: "waiting" }],
    markers: [],
  },
];

const gallery: GalleryModule<PatternSectionId> = {
  section: "timelines",
  title: "TraceTimeline",
  demos: [
    {
      name: "Three levels, parallel bars, a running bar, a retry, hatched waits, every marker, a long idle gap",
      render: () => (
        <WithState initial={{ expanded: new Set(["build", "build-2"]), selected: "build-2" as string | null }}>
          {(state, setState) => (
            <TraceTimeline
              nodes={NODES}
              range={{ start: 0, end: 9 * HOUR + 30 * MIN }}
              now={30 * MIN}
              nowLabel="Now"
              expanded={state.expanded}
              onExpandedChange={(next) => setState({ ...state, expanded: next })}
              selectedId={state.selected}
              onSelect={(id) => setState({ ...state, selected: id })}
              ariaLabel="Traces"
              hint="Arrow keys to move, plus and minus to zoom, 0 to fit."
              labels={LABELS}
              testId="gallery-trace"
            />
          )}
        </WithState>
      ),
    },
    {
      name: "Collapsed, nothing selected",
      render: () => (
        <WithState initial={{ expanded: new Set<string>(), selected: null as string | null }}>
          {(state, setState) => (
            <TraceTimeline
              nodes={NODES}
              range={{ start: 0, end: 60 * MIN }}
              expanded={state.expanded}
              onExpandedChange={(next) => setState({ ...state, expanded: next })}
              selectedId={state.selected}
              onSelect={(id) => setState({ ...state, selected: id })}
              ariaLabel="Traces"
              hint="Arrow keys to move."
              labels={LABELS}
              testId="gallery-trace-collapsed"
            />
          )}
        </WithState>
      ),
    },
  ],
};

export default gallery;
