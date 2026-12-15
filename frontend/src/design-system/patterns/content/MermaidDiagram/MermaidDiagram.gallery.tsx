import type { GalleryModule } from "../../../gallery/types";
import type { PatternSectionId } from "../../sections";
import MermaidDiagram from "./MermaidDiagram";

const LABELS = { diagram: "Diagram", source: "Show the source", error: "This diagram can't be drawn" };

const THREE_PLACES = `flowchart LR
  subgraph main["Main checkout"]
    m_api["api :8290"] --> m_db[("Postgres")]
    m_web["web :8490"] --> m_api
  end
  subgraph inst["Instance N"]
    i_api["api"] --> i_db[("own Postgres")]
    i_web["web"] --> i_api
  end
  subgraph clone["Worker clone"]
    c_tests["tests (SQLite)"]
  end`;

const gallery: GalleryModule<PatternSectionId> = {
  section: "content",
  title: "MermaidDiagram",
  demos: [
    { name: "An architecture: three places, one subgraph each", render: () => <MermaidDiagram source={THREE_PLACES} labels={LABELS} testId="gallery-mermaid" /> },
    { name: "Named by its accTitle", render: () => <MermaidDiagram source={"flowchart TB\n  accTitle: The setup flow\n  survey --> commands --> stack --> trial"} labels={LABELS} testId="gallery-mermaid-titled" /> },
    { name: "A source that doesn't parse: the error and the source", render: () => <MermaidDiagram source={"flowchart LR\n  a -->"} labels={LABELS} testId="gallery-mermaid-error" /> },
  ],
};

export default gallery;
