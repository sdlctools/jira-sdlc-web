import { createContext, useContext, type HTMLAttributes, type ReactNode } from "react";
import ExpandMoreRoundedIcon from "@mui/icons-material/ExpandMoreRounded";
import Accordion from "@mui/material/Accordion";
import AccordionDetails from "@mui/material/AccordionDetails";
import AccordionSummary from "@mui/material/AccordionSummary";
import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import type { Theme } from "@mui/material/styles";

/** The plate's accent along its start edge: neutral, or a state's colour (an item that needs a look is `error`). */
export type ExpandableRowTone = "neutral" | "info" | "success" | "warning" | "error";

export type ExpandableRowProps = {
  /** A short mark in a circle at the start: the item's number ("3"). */
  badge?: ReactNode;
  /** The item's name, the heading of the plate. */
  title: ReactNode;
  /** Beside the title: chips (status, a verdict). Not interactive: the plate is the expand button. */
  meta?: ReactNode;
  /** One line under the title, cut with an ellipsis: a preview of the content (`dir="auto"` for a reader's words). */
  preview?: ReactNode;
  /** At the end of the plate, before the chevron: a compact state (dots, a count). */
  trailing?: ReactNode;
  /** A line of figures under the plate's button, open or closed, that wraps on narrow windows: chips, a meter, links.
   * Outside the button (in the plate, between the heading and the region), so it may hold links. */
  figures?: ReactNode;
  tone?: ExpandableRowTone;
  expanded: boolean;
  onChange: (expanded: boolean) => void;
  /** The heading level the plate's title takes on the page (MUI renders the summary inside it). Default 3. */
  headingLevel?: 2 | 3 | 4;
  /** What opens under the plate. */
  children: ReactNode;
  /** The root's test id; the plate is `<testId>-summary`, the opened part `<testId>-details`. */
  testId: string;
};

/** The accent's colour from the theme (CSS variables when the theme has them, so it follows light and dark).
 * `borderInlineStartColor` isn't one of the props `sx` resolves palette keys for, hence the function. */
const accent = (tone: ExpandableRowTone) => (theme: Theme) => {
  const palette = theme.vars?.palette ?? theme.palette;
  return tone === "neutral" ? palette.divider : palette[tone].main;
};

type Figures = { figures: ReactNode; level: 2 | 3 | 4; testId: string };
const FiguresContext = createContext<Figures | null>(null);

/** The Accordion's heading slot when the row has figures: the heading as MUI's own (`all: unset`), then the figures'
 * line after it, outside the button. The slot's `ownerState` is MUI's, never the DOM's. */
function HeadingWithFigures({ children, className, ownerState: _ownerState, ...rest }: HTMLAttributes<HTMLHeadingElement> & { ownerState?: unknown }) {
  const shown = useContext(FiguresContext);
  if (shown === null) return null;
  return (
    <>
      <Box component={`h${shown.level}`} className={className} sx={{ all: "unset" }} {...rest}>{children}</Box>
      <Box
        data-testid={`${shown.testId}-figures`}
        sx={{ px: 2, pb: 1.25, mt: -0.5, display: "flex", flexWrap: "wrap", alignItems: "center", columnGap: 0.75, rowGap: 0.5 }}
      >
        {shown.figures}
      </Box>
    </>
  );
}

/**
 * **An item that opens in place** (MUI's `Accordion`, controlled): a plate with an accent along its start edge, a
 * numbered badge, the title with its chips, a one-line preview and a compact state at the end; the item's full view
 * opens under it. The plate is one button (`aria-expanded`, `aria-controls` the region). A list of them is a stack
 * of separate plates, not a joined accordion. `figures`, when given, is a wrapping line of its own under the button.
 */
function ExpandableRow({
  badge, title, meta, preview, trailing, figures, tone = "neutral", expanded, onChange, headingLevel = 3, children, testId,
}: ExpandableRowProps) {
  const withFigures = figures !== undefined && figures !== null && figures !== false;
  const row = (
    <Accordion
      expanded={expanded}
      onChange={(_, open) => onChange(open)}
      disableGutters
      variant="outlined"
      {...(withFigures ? { slots: { heading: HeadingWithFigures } } : { slotProps: { heading: { component: `h${headingLevel}` } } })}
      data-testid={testId}
      sx={{
        borderRadius: 2,
        overflow: "hidden",
        borderInlineStartWidth: 4,
        borderInlineStartColor: accent(tone),
        "&::before": { display: "none" },
        "&.Mui-expanded": { boxShadow: 2 },
      }}
    >
      <AccordionSummary
        expandIcon={<ExpandMoreRoundedIcon />}
        data-testid={`${testId}-summary`}
        sx={{
          px: 2,
          minHeight: 64,
          "&:hover": { bgcolor: "action.hover" },
          "& .MuiAccordionSummary-content": { my: 1.25, minWidth: 0, alignItems: "center", gap: 1.5 },
        }}
      >
        {badge !== undefined && (
          <Box
            aria-hidden
            sx={{
              flex: "none", width: 32, height: 32, borderRadius: "50%", display: "grid", placeItems: "center",
              bgcolor: expanded ? "primary.main" : "action.selected", color: expanded ? "primary.contrastText" : "text.primary",
              fontWeight: 700, fontSize: 14,
            }}
          >
            {badge}
          </Box>
        )}
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Stack direction="row" spacing={1} sx={{ alignItems: "center", flexWrap: "wrap", rowGap: 0.5 }}>
            <Typography component="span" variant="subtitle1" sx={{ fontWeight: 600 }}>{title}</Typography>
            {meta}
          </Stack>
          {preview !== undefined && (
            <Typography
              component="span"
              variant="body2"
              dir="auto"
              sx={{ display: "block", color: "text.secondary", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", mt: 0.25 }}
            >
              {preview}
            </Typography>
          )}
        </Box>
        {trailing !== undefined && <Box sx={{ flex: "none", display: { xs: "none", sm: "block" } }}>{trailing}</Box>}
      </AccordionSummary>
      <AccordionDetails data-testid={`${testId}-details`} sx={{ px: 2, pb: 2, pt: 0, borderTop: 1, borderColor: "divider" }}>
        <Box sx={{ pt: 2 }}>{children}</Box>
      </AccordionDetails>
    </Accordion>
  );
  return withFigures
    ? <FiguresContext.Provider value={{ figures, level: headingLevel, testId }}>{row}</FiguresContext.Provider>
    : row;
}

export default ExpandableRow;
