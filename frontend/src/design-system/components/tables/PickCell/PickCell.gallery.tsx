import { DEMO_ROWS, demoTable, textCell } from "../../../gallery/demoTable";
import type { GalleryModule } from "../../../gallery/types";
import WithState from "../../../gallery/WithState";
import PickCell from "./PickCell";

const gallery: GalleryModule = {
  section: "tables",
  title: "PickCell",
  demos: [
    {
      name: "A pick per row (the row's own click never fires from it)",
      render: () => (
        <WithState initial={new Set<string>(["g2"])}>
          {(picked, setPicked) =>
            demoTable(
              <>
                {textCell("")}
                {textCell("Name")}
              </>,
              DEMO_ROWS.map((row) => (
                <>
                  <PickCell
                    checked={picked.has(row.id)}
                    label={`Pick ${row.name}`}
                    testId={`gallery-pick-${row.id}`}
                    onToggle={() =>
                      setPicked((before) => {
                        const next = new Set(before);
                        if (next.has(row.id)) next.delete(row.id);
                        else next.add(row.id);
                        return next;
                      })
                    }
                  />
                  {textCell(row.name)}
                </>
              )),
            )
          }
        </WithState>
      ),
    },
  ],
};

export default gallery;
