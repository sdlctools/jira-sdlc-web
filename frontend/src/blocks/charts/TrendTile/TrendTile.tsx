import Box from "@mui/material/Box";
import Card from "@mui/material/Card";
import Chip from "@mui/material/Chip";
import Typography from "@mui/material/Typography";

import { Sparkline } from "../../../design-system/components/charts";
import { signedPercent } from "../../../lib/workspace/format";

export type TrendTileProps = {
  /** What is counted ("Commits"). */
  label: string;
  /** The headline figure, formatted ("3,596"); `null` when not measured at all. */
  value: string | null;
  /** The words for a figure that was never measured ("Not collected"). */
  notMeasuredLabel: string;
  /** The last window against the one before it, in percent; `null` when there is nothing to compare. */
  changePct: number | null;
  /** A rise is good (tokens spent is not; commits are). Decides the chip's and the line's colour. */
  riseIsGood?: boolean;
  /** The window's values, one per day. */
  values: readonly number[];
  /** The sparkline's name ("Commits per day, 2026-10-12 to 2026-11-10"). */
  sparklineLabel: string;
  /** The line under the figure ("Last 30 days: …"). */
  caption?: string;
  testId: string;
};

/**
 * **A headline figure with its trend** — an outlined card: what is counted, the figure, the change
 * against the window before as a signed chip, and the window's shape as a sparkline. A figure never
 * measured reads as such, not as 0.
 */
function TrendTile({ label, value, notMeasuredLabel, changePct, riseIsGood = true, values, sparklineLabel, caption, testId }: TrendTileProps) {
  const good = changePct === null || changePct === 0 ? null : changePct > 0 === riseIsGood;
  const tone = good === null ? "neutral" : good ? "rise" : "fall";
  return (
    <Card variant="outlined" data-testid={testId} sx={{ p: 2, display: "flex", flexDirection: "column", gap: 0.5, height: "100%" }}>
      <Typography variant="body2" component="h2" sx={{ color: "text.secondary" }}>
        {label}
      </Typography>
      <Box sx={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 1 }}>
        <Typography variant="h4" component="p" data-testid={`${testId}-value`} sx={{ fontWeight: 800, fontVariantNumeric: "tabular-nums" }}>
          <span dir="ltr">{value ?? notMeasuredLabel}</span>
        </Typography>
        {changePct !== null && (
          <Chip
            size="small"
            data-testid={`${testId}-change`}
            label={<span dir="ltr">{signedPercent(changePct)}</span>}
            color={good === null ? "default" : good ? "success" : "error"}
          />
        )}
      </Box>
      {caption !== undefined && (
        <Typography variant="caption" sx={{ color: "text.secondary" }}>
          {caption}
        </Typography>
      )}
      <Box sx={{ mt: "auto" }}>
        <Sparkline values={values} tone={tone} label={sparklineLabel} testId={`${testId}-sparkline`} />
      </Box>
    </Card>
  );
}

export default TrendTile;
