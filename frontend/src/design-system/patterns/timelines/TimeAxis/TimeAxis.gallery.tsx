import type { GalleryModule } from "../../../gallery/types";
import type { PatternSectionId } from "../../sections";
import TimeAxis from "./TimeAxis";
import { createTimeScale } from "./timeScale";

const HOUR = 3_600_000;
const gallery: GalleryModule<PatternSectionId> = {
  section: "timelines",
  title: "TimeAxis",
  demos: [
    {
      name: "Ticks over nine hours with an idle gap",
      render: () => {
        const scale = createTimeScale({
          range: { start: 0, end: 9 * HOUR },
          width: 640,
          gaps: [{ start: HOUR, end: 8 * HOUR }],
          gapWidth: 28,
        });
        return <TimeAxis scale={scale} now={30 * 60_000} nowLabel="Now" testId="gallery-axis" />;
      },
    },
    {
      name: "Seconds, no now line — שם בעברית",
      render: () => {
        const scale = createTimeScale({ range: { start: 0, end: 120_000 }, width: 640 });
        return <TimeAxis scale={scale} testId="gallery-axis-sec" />;
      },
    },
  ],
};

export default gallery;
