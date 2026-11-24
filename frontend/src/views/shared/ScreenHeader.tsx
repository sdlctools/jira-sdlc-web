import type { ReactNode } from "react";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import { useOwnPageHeading } from "../main/pageTitle";

/**
 * **A screen's visible title** — the page's one `h1`, so the shell's hidden
 * one steps aside (`useOwnPageHeading`) — with an optional line under it and
 * actions at the inline end.
 */
export default function ScreenHeader({
  title,
  subtitle,
  actions,
}: {
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
}) {
  useOwnPageHeading();
  return (
    <Box sx={{ display: "flex", alignItems: "flex-start", gap: 2, flexWrap: "wrap", mb: 3 }}>
      <Box sx={{ flexGrow: 1, minWidth: 0 }}>
        <Typography variant="h2" component="h1">
          {title}
        </Typography>
        {subtitle !== undefined && (
          <Typography sx={{ color: "text.secondary", mt: 0.5 }}>{subtitle}</Typography>
        )}
      </Box>
      {actions}
    </Box>
  );
}
