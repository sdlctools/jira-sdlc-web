import Box from "@mui/material/Box";

import type { GalleryModule } from "../../../gallery/types";
import CopyField from "./CopyField";

const WORDS = { copyLabel: "Copy", copiedLabel: "Copied.", failedLabel: "Could not copy — select the text instead." };
const KEY = "sk_live_51NxR2fQ8vT0aZ4mH7kYpL3cW9dE6uJ";
const CSV = 'id,name,amount\n1,Northwind order,2700\n2,Contoso renewal,2650\n3,Fabrikam invoice,2720';

const gallery: GalleryModule = {
  section: "forms",
  title: "CopyField",
  demos: [
    { name: "An API key", render: () => <Box sx={{ maxWidth: 360 }}><CopyField label="API key" value={KEY} {...WORDS} testId="gallery-copy-key" /></Box> },
    { name: "A CSV — several lines", render: () => <Box sx={{ maxWidth: 360 }}><CopyField label="CSV" value={CSV} {...WORDS} testId="gallery-copy-csv" /></Box> },
    {
      name: "Copy off, with its reason",
      render: () => (
        <Box sx={{ maxWidth: 360 }}>
          <CopyField label="Share link" value="https://example.com/s/draft" disabled disabledHint="Publish the document first." {...WORDS} testId="gallery-copy-off" />
        </Box>
      ),
    },
  ],
};

export default gallery;
