import Box from "@mui/material/Box";

/**
 * A stand-in for a record's preview image in the cards' demos: a gradient in
 * the theme's own primary and secondary colours, so the card restyles with
 * the theme the way a real preview would.
 */
export const demoPreview = (
  <Box
    aria-hidden="true"
    sx={(theme) => {
      const palette = theme.vars?.palette ?? theme.palette;
      return {
        width: "100%",
        height: "100%",
        backgroundImage: `linear-gradient(135deg, ${palette.primary.main}, ${palette.secondary.main})`,
      };
    }}
  />
);
