import type { GalleryModule } from "../../../design-system/gallery/types";
import type { BlockFamilyId } from "../../families";
import TrendTile from "./TrendTile";
import { COMMITS } from "./fixtures";

const gallery: GalleryModule<BlockFamilyId> = {
  section: "charts",
  title: "TrendTile",
  demos: [
    { name: "Falling", render: () => <TrendTile label="Commits" value="3,596" notMeasuredLabel="Not collected" changePct={COMMITS.change_pct} values={COMMITS.values} sparklineLabel="Commits per day" caption="Last 30 days: 2026-10-12 to 2026-11-10" testId="gallery-trend-fall" /> },
    { name: "Rising", render: () => <TrendTile label="Total tokens" value="10,624,098,387" notMeasuredLabel="Not collected" changePct={93} values={[...COMMITS.values].reverse()} sparklineLabel="Tokens per day" testId="gallery-trend-rise" /> },
    { name: "Not measured", render: () => <TrendTile label="Conversations" value={null} notMeasuredLabel="Not collected" changePct={null} values={[]} sparklineLabel="Conversations per day" testId="gallery-trend-none" /> },
  ],
};

export default gallery;
