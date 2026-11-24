import Box from "@mui/material/Box";

import type { GalleryModule } from "../../../gallery/types";
import WithState from "../../../gallery/WithState";
import SelectAutocomplete, { type AutocompleteOption } from "./SelectAutocomplete";

const COUNTRIES: AutocompleteOption[] = [
  { value: "DE", label: "DE Germany", group: "Europe" },
  { value: "FR", label: "FR France", group: "Europe" },
  { value: "IL", label: "IL Israel", group: "Asia" },
  { value: "JP", label: "JP Japan", group: "Asia" },
  { value: "BR", label: "BR Brazil", group: "South America" },
];

const EVENTS: AutocompleteOption[] = [
  { value: "kickoff-2026", label: "Kick-off, Lisbon 2026" },
  { value: "summit-2025", label: "Product summit 2025" },
  { value: "retreat-2024", label: "Team retreat 2024" },
];

const gallery: GalleryModule = {
  section: "autocompletes",
  title: "SelectAutocomplete",
  demos: [
    {
      name: "Grouped, LTR options (country codes)",
      render: () => (
        <Box sx={{ maxWidth: 360 }}>
          <WithState initial={null as string | null}>
            {(value, setValue) => (
              <SelectAutocomplete label="Country" value={value} onChange={setValue} options={COUNTRIES} optionDir="ltr" placeholder="Type IL or japan" testId="gallery-select-auto" />
            )}
          </WithState>
        </Box>
      ),
    },
    {
      name: "Flat, a value chosen",
      render: () => (
        <Box sx={{ maxWidth: 360 }}>
          <WithState initial={"retreat-2024" as string | null}>
            {(value, setValue) => <SelectAutocomplete label="Event" value={value} onChange={setValue} options={EVENTS} testId="gallery-select-auto-flat" />}
          </WithState>
        </Box>
      ),
    },
    {
      name: "Not clearable",
      render: () => (
        <Box sx={{ maxWidth: 360 }}>
          <WithState initial={"summit-2025" as string | null}>
            {(value, setValue) => (
              <SelectAutocomplete label="Event" value={value} onChange={setValue} options={EVENTS} clearable={false} testId="gallery-select-auto-required" />
            )}
          </WithState>
        </Box>
      ),
    },
  ],
};

export default gallery;
