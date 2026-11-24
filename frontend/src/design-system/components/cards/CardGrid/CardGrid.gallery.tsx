import { demoPreview } from "../../../gallery/demoPreview";
import type { GalleryModule } from "../../../gallery/types";
import FolderCard from "../FolderCard/FolderCard";
import RecordCard from "../RecordCard/RecordCard";
import CardGrid from "./CardGrid";
import type { CardSize } from "./cardGridColumns";

const grid = (size: CardSize) => (
  <CardGrid size={size} testId={`gallery-card-grid-${size}`}>
    <FolderCard name="Projects" count="12 documents" onOpen={() => {}} openLabel="Open Projects" testId={`gallery-grid-${size}-folder`} />
    {["Landing page", "Quarterly report", "Brand guidelines", "Onboarding"].map((name) => (
      <RecordCard
        key={name}
        preview={demoPreview}
        name={name}
        caption="24 pages"
        onOpen={() => {}}
        openLabel={`Open ${name}`}
        testId={`gallery-grid-${size}-${name}`}
      />
    ))}
  </CardGrid>
);

const gallery: GalleryModule = {
  section: "cards",
  title: "CardGrid",
  demos: [
    { name: "Compact (160 px) — a folder stands as tall as its neighbours", render: () => grid("compact") },
    { name: "Medium (220 px)", render: () => grid("medium") },
    { name: "Comfortable (260 px)", render: () => grid("comfortable") },
  ],
};

export default gallery;
