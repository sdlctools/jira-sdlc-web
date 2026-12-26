import Box from "@mui/material/Box";
import { visuallyHidden } from "../../a11y";
import { meterTone, type MeterTone } from "./meterTone";


export type MeterChipProps = {
  /** How much is used, in the unit of `max`. */
  value: number;
  /** The whole; null = unknown: no bar and no meter role, only the text. */
  max: number | null;
  /** What is in view, as the screen words it ("275K / 1M", "300K · window unknown"). */
  text: string;
  /** Its accessible name ("Context"), read before the text and kept out of sight. */
  label: string;
  /** A visible name before the text, in the page's direction ("Context"), as a row of figures names each. */
  caption?: string;
  /** The exact numbers: the tooltip and, with a bar, the meter's spoken value. */
  description?: string;
  /** The shares (0–1) the bar turns `warning`, then `error`, at. */
  warnAt: number;
  highAt: number;
  /** No outline nor its room: a figure among others in a row, where a chip each would crowd it. */
  plain?: boolean;
  testId: string;
};

const FILL: Record<MeterTone, string> = { neutral: "text.secondary", warning: "warning.main", error: "error.main" };

/**
 * **A share of a whole, in a chip** — its text and a small bar as long as the share, in a theme colour: neutral under
 * `warnAt`, `warning` from it, `error` from `highAt`. A `meter` (`aria-valuenow`, `-max`, `-text`) named by `label`;
 * the text is always there, so the colour is never the only signal. An unknown whole draws no bar and makes up no
 * share: the text says so. Not a control. Domain-free.
 */
function MeterChip({ value, max, text, label, caption, description, warnAt, highAt, plain = false, testId }: MeterChipProps) {
  const share = max !== null && max > 0 ? value / max : null;
  const tone = meterTone(share, warnAt, highAt);
  const meter = share !== null
    ? { role: "meter", "aria-label": label, "aria-valuenow": value, "aria-valuemin": 0, "aria-valuemax": max ?? undefined, "aria-valuetext": description ?? text }
    : {};
  return (
    <Box
      component="span"
      title={description}
      data-testid={testId}
      data-tone={tone}
      {...meter}
      sx={{
        // Its hidden label is laid out in it, never in the page, which would get scrollbars of its own.
        position: "relative",
        display: "inline-flex", alignItems: "center", gap: 0.75, height: 24, width: "fit-content",
        ...(plain ? {} : { px: 1, borderRadius: 3, border: 1, borderColor: tone === "neutral" ? "divider" : `${tone}.main` }), whiteSpace: "nowrap", verticalAlign: "middle",
      }}
    >
      {share === null && caption === undefined && <Box component="span" sx={visuallyHidden}>{label} </Box>}
      {caption !== undefined && <Box component="span" sx={{ typography: "caption", color: "text.secondary" }}>{caption}</Box>}
      <Box component="span" dir="ltr" sx={{ typography: "caption", fontVariantNumeric: "tabular-nums" }}>{text}</Box>
      {share !== null && (
        <Box component="span" aria-hidden="true" sx={{ width: 40, height: 6, borderRadius: 3, bgcolor: "action.hover", overflow: "hidden", display: "inline-block" }}>
          <Box component="span" data-testid={`${testId}-fill`} style={{ width: `${Math.max(0, Math.min(100, Math.round(share * 1000) / 10))}%` }} sx={{ display: "block", height: "100%", bgcolor: FILL[tone] }} />
        </Box>
      )}
    </Box>
  );
}

export default MeterChip;
