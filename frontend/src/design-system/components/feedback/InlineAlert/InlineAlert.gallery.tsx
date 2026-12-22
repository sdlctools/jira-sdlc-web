import Box from "@mui/material/Box";
import Button from "@mui/material/Button";

import type { GalleryModule } from "../../../gallery/types";
import InlineAlert from "./InlineAlert";

const gallery: GalleryModule = {
  section: "feedback",
  title: "InlineAlert",
  demos: [
    { name: "Error", render: () => <InlineAlert severity="error" testId="gallery-alert-error">The file could not be read.</InlineAlert> },
    {
      name: "Error with a title and an LTR detail block",
      render: () => (
        <InlineAlert severity="error" title="Not a CSV" detail={'id,name,amount\n3,"Fabrikam invoice,2720 — unclosed quote at line 3'} testId="gallery-alert-detail">
          The third line could not be read.
        </InlineAlert>
      ),
    },
    { name: "Success", render: () => <InlineAlert severity="success" testId="gallery-alert-success">Downloaded export-2026-09-28.zip.</InlineAlert> },
    {
      name: "Warning, outlined, with an action",
      render: () => (
        <InlineAlert
          severity="warning"
          variant="outlined"
          action={
            <Button color="inherit" size="small">
              Edit
            </Button>
          }
          testId="gallery-alert-warning"
        >
          This invoice cannot be sent: the customer has no address.
        </InlineAlert>
      ),
    },
    {
      name: "Two actions, in a narrow panel: they go under the words",
      render: () => (
        <Box sx={{ width: 280 }}>
          <InlineAlert
            severity="warning"
            title="Paused"
            action={
              <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1 }}>
                <Button color="inherit" size="small">Resume at six</Button>
                <Button color="inherit" size="small">Resume now</Button>
              </Box>
            }
            testId="gallery-alert-narrow"
          >
            The import waits for the rate limit to reset.
          </InlineAlert>
        </Box>
      ),
    },
    { name: "Info, dense, dismissible", render: () => <InlineAlert severity="info" dense onClose={() => {}} testId="gallery-alert-info">Nothing is written until you confirm.</InlineAlert> },
  ],
};

export default gallery;
