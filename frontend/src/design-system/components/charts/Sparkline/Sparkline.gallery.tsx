import type { GalleryModule } from "../../../gallery/types";
import Sparkline from "./Sparkline";

const WEEKS = [3, 5, 2, 8, 6, 4, 9, 12, 7, 5, 6, 10, 14, 9, 8, 11, 6, 4, 7, 9, 13, 15, 10, 8, 6, 9, 12, 7, 5, 8];

const gallery: GalleryModule = {
  section: "charts",
  title: "Sparkline",
  demos: [
    { name: "Neutral", render: () => <Sparkline values={WEEKS} label="Commits per day" testId="gallery-sparkline-neutral" /> },
    { name: "Rising", render: () => <Sparkline values={WEEKS} tone="rise" label="Tokens per day" testId="gallery-sparkline-rise" /> },
    { name: "Falling", render: () => <Sparkline values={[...WEEKS].reverse()} tone="fall" label="Issues per day" testId="gallery-sparkline-fall" /> },
    { name: "All zero", render: () => <Sparkline values={[0, 0, 0, 0]} label="Nothing" testId="gallery-sparkline-zero" /> },
    { name: "Nothing yet", render: () => <Sparkline values={[]} label="No data" testId="gallery-sparkline-empty" /> },
  ],
};

export default gallery;
