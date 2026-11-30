import type { GalleryModule } from "../../../design-system/gallery/types";
import type { BlockFamilyId } from "../../families";
import ConversationGrid from "./ConversationGrid";
import { TILES } from "./fixtures";

const props = {
  openLabel: (tile: { name: string }) => `Open ${tile.name}'s transcript`,
  linesLabel: (tile: { name: string }) => `${tile.name}'s last lines`,
  noLinesLabel: "Nothing yet",
  emptyLabel: "No conversation yet",
  ariaLabel: "The job's conversations",
  onOpen: () => undefined,
};

const gallery: GalleryModule<BlockFamilyId> = {
  section: "conversations",
  title: "ConversationGrid",
  demos: [
    { name: "A job's runs", render: () => <ConversationGrid tiles={TILES} {...props} testId="gallery-grid" /> },
    { name: "Three lines each", render: () => <ConversationGrid tiles={TILES} maxLines={3} {...props} testId="gallery-grid-short" /> },
    { name: "Empty", render: () => <ConversationGrid tiles={[]} {...props} testId="gallery-grid-empty" /> },
  ],
};

export default gallery;
