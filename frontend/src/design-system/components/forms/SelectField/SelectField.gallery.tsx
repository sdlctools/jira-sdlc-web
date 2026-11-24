import Box from "@mui/material/Box";

import type { GalleryModule } from "../../../gallery/types";
import WithState from "../../../gallery/WithState";
import SelectField from "./SelectField";

const CATEGORIES = [
  { value: "INV", label: "INV Invoices" },
  { value: "RCP", label: "RCP Receipts" },
  { value: "CTR", label: "CTR Contracts and signed agreements" },
];

const gallery: GalleryModule = {
  section: "forms",
  title: "SelectField",
  demos: [
    {
      name: "With an “any” first choice (a filter)",
      render: () => (
        <WithState initial="">
          {(value, setValue) => (
            <SelectField label="Category" value={value} onChange={setValue} options={CATEGORIES} emptyOption="All categories" optionDir="ltr" testId="gallery-select" />
          )}
        </WithState>
      ),
    },
    {
      name: "Its label read, not drawn — a filter under its column's header (labelHidden)",
      render: () => (
        <WithState initial="">
          {(value, setValue) => (
            <SelectField label="Category" labelHidden value={value} onChange={setValue} options={CATEGORIES} emptyOption="All categories" optionDir="ltr" testId="gallery-select-hidden" />
          )}
        </WithState>
      ),
    },
    {
      name: "A required choice, full width",
      render: () => (
        <WithState initial="open">
          {(value, setValue) => (
            <SelectField
              label="Status"
              value={value}
              onChange={setValue}
              options={[
                { value: "open", label: "Open" },
                { value: "won", label: "Won" },
                { value: "lost", label: "Lost" },
              ]}
              fullWidth
              testId="gallery-select-status"
            />
          )}
        </WithState>
      ),
    },
    {
      name: "In a column narrower than its floor — it fits, it does not overflow",
      render: () => (
        <WithState initial="open">
          {(value, setValue) => (
            <Box sx={{ width: 120, outline: "1px dashed", outlineColor: "divider" }}>
              <SelectField
                label="Status"
                value={value}
                onChange={setValue}
                options={[
                  { value: "open", label: "Open — waiting for an answer" },
                  { value: "won", label: "Won" },
                ]}
                testId="gallery-select-narrow"
              />
            </Box>
          )}
        </WithState>
      ),
    },
    {
      name: "Waiting for its choices — disabled, with a helper",
      render: () => (
        <SelectField label="Category" value="" onChange={() => {}} options={[]} emptyOption="All categories" disabled helperText="The categories are loading…" testId="gallery-select-off" />
      ),
    },
  ],
};

export default gallery;
