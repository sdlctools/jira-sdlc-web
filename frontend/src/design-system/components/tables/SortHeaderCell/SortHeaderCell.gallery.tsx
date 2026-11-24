import { demoTable, textCell } from "../../../gallery/demoTable";
import type { GalleryModule } from "../../../gallery/types";
import WithState from "../../../gallery/WithState";
import NumberCell from "../NumberCell/NumberCell";
import type { SortDirection } from "../useTableUrlState/sortRows";
import SortHeaderCell from "./SortHeaderCell";

type Column = "name" | "amount";

const gallery: GalleryModule = {
  section: "tables",
  title: "SortHeaderCell",
  demos: [
    {
      name: "Start-aligned text column and end-aligned number column (click either)",
      render: () => (
        <WithState initial={{ sort: "name" as Column, direction: "asc" as SortDirection }}>
          {(state, set) => {
            const onSort = (column: Column) =>
              set((before) =>
                before.sort === column
                  ? { ...before, direction: before.direction === "asc" ? "desc" : "asc" }
                  : { sort: column, direction: column === "amount" ? "desc" : "asc" },
              );
            return demoTable(
              <>
                <SortHeaderCell column="name" label="Player" {...state} onSort={onSort} testId="gallery-sort-name" />
                <SortHeaderCell column="amount" label="Amount" {...state} onSort={onSort} align="end" testId="gallery-sort-amount" />
              </>,
              [
                <>
                  {textCell("Lovelace")}
                  <NumberCell value={2700} />
                </>,
                <>
                  {textCell("Turing")}
                  <NumberCell value={2650} />
                </>,
              ],
            );
          }}
        </WithState>
      ),
    },
  ],
};

export default gallery;
