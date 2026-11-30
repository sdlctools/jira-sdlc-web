import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import type { GalleryModule } from "../../../gallery/types";
import WithState from "../../../gallery/WithState";
import { LabelChip } from "../../tables";
import ExpandableRow from "./ExpandableRow";

const ITEMS = [
  { id: "a", n: 1, title: "Introduction", tone: "success" as const, chip: <LabelChip label="Done" tone="success" />,
    preview: "Welcome, and thanks for joining. Today we look at three things that changed this quarter." },
  { id: "b", n: 2, title: "The numbers", tone: "error" as const, chip: <LabelChip label="Needs a look" tone="error" />,
    preview: "Revenue grew, but the cost of each new customer grew faster, and that is the part to fix." },
  { id: "c", n: 3, title: "צעדים הבאים", tone: "neutral" as const, chip: <LabelChip label="Waiting" tone="secondary" />,
    preview: "שלושה שינויים לרבעון הבא." },
];

const gallery: GalleryModule = {
  section: "lists",
  title: "ExpandableRow",
  demos: [
    {
      name: "A list of items, one open, one needing a look",
      render: () => (
        <WithState initial={"b"}>
          {(open, setOpen) => (
            <Stack spacing={1.5} sx={{ maxWidth: 640 }}>
              {ITEMS.map((item) => (
                <ExpandableRow key={item.id} badge={item.n} title={item.title} meta={item.chip} preview={item.preview}
                  trailing={<Typography variant="caption">2 / 3</Typography>} tone={item.tone}
                  expanded={open === item.id} onChange={(o) => setOpen(o ? item.id : "")} testId={`gallery-expandable-${item.id}`}>
                  <Typography variant="body2" dir="auto">{item.preview}</Typography>
                </ExpandableRow>
              ))}
            </Stack>
          )}
        </WithState>
      ),
    },
    {
      name: "With a line of figures (chips and a link), closed",
      render: () => (
        <WithState initial={false}>
          {(open, setOpen) => (
            <ExpandableRow title="Run 223" meta={<LabelChip label="Running" tone="info" />} preview="Nov 30, 2026, 10:12"
              figures={<>
                <LabelChip label="opus-high" tone="secondary" />
                <LabelChip label="42 turns" tone="secondary" />
                <LabelChip label="$3.10" tone="secondary" />
                <Link href="https://github.com/o/r/pull/7" target="_blank" rel="noreferrer" variant="body2" dir="ltr">o/r#7</Link>
              </>}
              expanded={open} onChange={setOpen} headingLevel={4} testId="gallery-expandable-figures">
              <Typography variant="body2">What opens under it.</Typography>
            </ExpandableRow>
          )}
        </WithState>
      ),
    },
    {
      name: "Title only, closed",
      render: () => (
        <WithState initial={false}>
          {(open, setOpen) => (
            <ExpandableRow title="A plain item" expanded={open} onChange={setOpen} testId="gallery-expandable-plain">
              <Typography variant="body2">What opens under it.</Typography>
            </ExpandableRow>
          )}
        </WithState>
      ),
    },
  ],
};

export default gallery;
