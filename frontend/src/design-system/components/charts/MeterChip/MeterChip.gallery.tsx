import Stack from "@mui/material/Stack";

import type { GalleryModule } from "../../../gallery/types";
import MeterChip from "./MeterChip";

const meter = (value: number, testId: string) => (
  <MeterChip value={value} max={1_000_000} text={`${Math.round(value / 1000)}K / 1M`} label="Context"
    description={`${value.toLocaleString()} of 1,000,000 tokens (${Math.round(value / 10_000)}%)`} warnAt={0.7} highAt={0.85} testId={testId} />
);

const gallery: GalleryModule = {
  section: "charts",
  title: "MeterChip",
  demos: [
    {
      name: "Under the warning, from it, from the high mark",
      render: () => (
        <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap" }}>
          {meter(275_000, "gallery-meter-neutral")}
          {meter(720_000, "gallery-meter-warning")}
          {meter(910_000, "gallery-meter-error")}
        </Stack>
      ),
    },
    {
      name: "An unknown whole: the text only",
      render: () => <MeterChip value={300_000} max={null} text="300K · חלון לא ידוע" label="הקשר" warnAt={0.7} highAt={0.85} testId="gallery-meter-unknown" />,
    },
    {
      name: "With a caption",
      render: () => <MeterChip value={275_000} max={1_000_000} text="275K / 1M" label="Context" caption="Context" warnAt={0.7} highAt={0.85} testId="gallery-meter-caption" />,
    },
    {
      name: "Plain: a figure in a row",
      render: () => <MeterChip value={720_000} max={1_000_000} text="720K / 1M" label="Context" caption="Context" plain warnAt={0.7} highAt={0.85} testId="gallery-meter-plain" />,
    },
  ],
};

export default gallery;
