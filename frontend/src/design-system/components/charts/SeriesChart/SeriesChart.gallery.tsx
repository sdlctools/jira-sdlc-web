import type { GalleryModule } from "../../../gallery/types";
import SeriesChart from "./SeriesChart";

/** A conversation's context, call by call: it grows, a compaction drops it, it grows again. */
const GROWTH = Array.from({ length: 120 }, (_, i) => (i < 80 ? 20_000 + i * 2_400 : 40_000 + (i - 80) * 2_000));
const STEADY = Array.from({ length: 40 }, (_, i) => 30_000 + i * 3_100);

const gallery: GalleryModule = {
  section: "charts",
  title: "SeriesChart",
  demos: [
    {
      name: "Grows steadily, its end marked",
      render: () => <SeriesChart values={STEADY} label="Context size, call by call" endLabel="At the end" pointTitle={(i, v) => `Call ${i + 1} · ${v.toLocaleString()}`} testId="gallery-series-steady" />,
    },
    {
      name: "A peak before the end (a compaction)",
      render: () => <SeriesChart values={GROWTH} label="Context size, call by call" peakLabel="Peak" endLabel="At the end" height={200} testId="gallery-series-peak" />,
    },
    { name: "One value", render: () => <SeriesChart values={[42_000]} label="One call" testId="gallery-series-one" /> },
    { name: "Nothing yet", render: () => <SeriesChart values={[]} label="No calls" testId="gallery-series-empty" /> },
  ],
};

export default gallery;
