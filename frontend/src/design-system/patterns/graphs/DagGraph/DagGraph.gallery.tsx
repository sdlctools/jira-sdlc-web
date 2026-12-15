import type { GalleryModule } from "../../../gallery/types";
import type { PatternSectionId } from "../../sections";
import DagGraph from "./DagGraph";

const words = { label: "Features", dependsText: (ids: string[]) => (ids.length ? `depends on ${ids.join(", ")}` : ""), emptyLabel: "No features." };

const NODES = [
  { id: "P-1", heading: "P-1", title: "The model and its API", tone: "success.main", badge: "merged", meta: "PR #57 · QA 12/12" },
  { id: "P-2", heading: "P-2", title: "The list screen", tone: "secondary.main", badge: "in review", meta: "PR #58" },
  { id: "P-3", heading: "P-3", title: "כלי שורת הפקודה", tone: "warning.main", badge: "ready", action: <button type="button">Start</button> },
  { id: "P-4", heading: "P-4", title: "The waiting page", tone: "text.disabled", badge: "blocked", meta: "waits for P-2", waiting: true },
  { id: "P-5", heading: "P-5", title: "Docs", tone: "text.disabled", badge: "blocked", meta: "waits for P-3, P-4", waiting: true },
];
const EDGES = [
  { from: "P-1", to: "P-2", met: true }, { from: "P-1", to: "P-3", met: true }, { from: "P-2", to: "P-4", met: false },
  { from: "P-3", to: "P-5", met: false }, { from: "P-4", to: "P-5", met: false },
];

const gallery: GalleryModule<PatternSectionId> = {
  section: "graphs",
  title: "DagGraph",
  demos: [
    {
      name: "Five nodes from a start to an end, two met dependencies",
      render: () => (
        <DagGraph nodes={NODES} edges={EDGES} start={{ title: "Start", caption: "from the base" }}
          end={{ title: "Final check", caption: "when all merge", waiting: true }} {...words} testId="demo-dag" />
      ),
    },
    {
      name: "No edges: everything in parallel",
      render: () => <DagGraph nodes={NODES.slice(0, 3)} edges={[]} {...words} testId="demo-dag-flat" />,
    },
    { name: "Empty", render: () => <DagGraph nodes={[]} edges={[]} {...words} testId="demo-dag-empty" /> },
  ],
};

export default gallery;
