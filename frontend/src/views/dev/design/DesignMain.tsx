import Box from "@mui/material/Box";
import { useColorScheme } from "@mui/material/styles";
import { useParams } from "react-router";

import DesignGallery from "../../../design-system/gallery/DesignGallery";
import { useThemeChoice } from "../../../theme/themeChoice";
import { useOwnPageHeading } from "../../main/pageTitle";
import { blocksTier } from "./blocksTier";

/** A page — `/dev/design/<section>/<component>`, `/dev/design/patterns/<section>/<component>`. */
const sectionPath = (page: string) => `/dev/design/${page.split("/").map(encodeURIComponent).join("/")}`;

/**
 * **The design gallery's route** (`/dev/design/*`, dev-only): every component
 * of the design system and its variations, one page each, opened on the
 * reader's own theme and scheme. `/dev/design` and an unknown page land on
 * the first. Reached only through `routes.tsx`'s Development routes, so it
 * never ships. To add a tier of the app's own components, discover their
 * `*.gallery.tsx` files here and pass them as `tiers` (`docs/design/README.md`).
 */
export default function DesignMain() {
  const page = useParams()["*"]?.replace(/\/+$/, "");
  const { themeId } = useThemeChoice();
  const { mode, systemMode } = useColorScheme();
  const resolved = systemMode ?? mode;
  // The gallery's own title is the page's `h1`.
  useOwnPageHeading();
  return (
    <Box data-testid="design-gallery-wrapper" sx={{ height: "100%" }}>
      <DesignGallery
        section={page === "" ? undefined : page}
        sectionPath={sectionPath}
        startPath="/dev/design"
        initialThemeId={themeId}
        initialMode={resolved === "dark" ? "dark" : "light"}
        tiers={[blocksTier]}
      />
    </Box>
  );
}
