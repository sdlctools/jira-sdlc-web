import type { GalleryModule } from "../../../gallery/types";
import StackedChart from "./StackedChart";

const DAYS = Array.from({ length: 30 }, (_, i) => `2026-10-${String(i + 1).padStart(2, "0")}`);
const wave = (phase: number, scale: number) => DAYS.map((_, i) => Math.max(0, Math.round(scale * (1 + Math.sin(i / 3 + phase)))));
const SERIES = [
  { id: "ced", label: "CED", values: wave(0, 40), slot: 0 },
  { id: "cta", label: "CTA", values: wave(1, 90), slot: 1 },
  { id: "jst", label: "JST", values: wave(2, 60), slot: 2 },
  { id: "ths", label: "THS", values: wave(3, 30), slot: 3 },
];

const gallery: GalleryModule = {
  section: "charts",
  title: "StackedChart",
  demos: [
    { name: "Areas", render: () => <StackedChart axis={DAYS} series={SERIES} label="Tokens per day, by project" testId="gallery-stacked-area" /> },
    {
      name: "Bars with markers",
      render: () => <StackedChart axis={DAYS} series={SERIES} variant="bars" markers={[{ index: 9, title: "v0.9.0" }, { index: 24, title: "v0.9.4" }]} label="Commits per day, by project" height={120} testId="gallery-stacked-bars" />,
    },
    { name: "One series, Hebrew legend", render: () => <StackedChart axis={DAYS} series={[{ id: "he", label: "פרויקט", values: wave(0, 10), slot: 4 }]} label="ערכים" testId="gallery-stacked-he" /> },
    { name: "Nothing yet", render: () => <StackedChart axis={[]} series={[]} label="No data" testId="gallery-stacked-empty" /> },
  ],
};

export default gallery;
