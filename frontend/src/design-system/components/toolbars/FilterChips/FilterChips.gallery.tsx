import type { GalleryModule } from "../../../gallery/types";
import WithState from "../../../gallery/WithState";
import FilterChips from "./FilterChips";

const OPTIONS = [
  { value: "paid", label: "Paid", count: 12 },
  { value: "late", label: "Late", count: 3 },
  { value: "disputed", label: "Disputed", count: 0 },
  { value: "hebrew", label: "ממתין לאישור", count: 5 },
];

const gallery: GalleryModule = {
  section: "toolbars",
  title: "FilterChips",
  demos: [
    {
      name: "Several values, each with its count",
      render: () => (
        <WithState<string[]> initial={["late"]}>
          {(value, setValue) => (
            <FilterChips value={value} onChange={setValue} options={OPTIONS} countLabel="invoices" ariaLabel="Filter by state" testId="gallery-filter-chips" />
          )}
        </WithState>
      ),
    },
    {
      name: "No counts",
      render: () => (
        <WithState<string[]> initial={[]}>
          {(value, setValue) => (
            <FilterChips value={value} onChange={setValue} options={OPTIONS.map(({ value: v, label }) => ({ value: v, label }))} ariaLabel="Filter by state, no counts" testId="gallery-filter-chips-plain" />
          )}
        </WithState>
      ),
    },
  ],
};

export default gallery;
