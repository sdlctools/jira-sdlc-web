import { useTheme } from "@mui/material/styles";
import Box from "@mui/material/Box";

export type SparklineTone = "rise" | "fall" | "neutral";

export type SparklineProps = {
  /** The values in order, left to right. */
  values: readonly number[];
  /** The image's accessible name ("Commits per day, 12 Oct to 10 Nov"). */
  label: string;
  /** The line's colour: `rise` (success), `fall` (error), `neutral` (primary). Default `neutral`. */
  tone?: SparklineTone;
  /** Height in px. Default 48. */
  height?: number;
  testId: string;
};

const W = 300;
const H = 40;

/**
 * **A trend in a line** — a small line over a faint area, no axes and no
 * figures: the shape of the last weeks beside a headline number. Zero sits at
 * the bottom; the line stretches to its box's width. An image to a screen
 * reader, named by `label`. Domain-free.
 */
function Sparkline({ values, label, tone = "neutral", height = 48, testId }: SparklineProps) {
  const theme = useTheme();
  const palette = theme.vars?.palette ?? theme.palette;
  const color = tone === "rise" ? palette.success.main : tone === "fall" ? palette.error.main : palette.primary.main;
  const n = values.length;
  const max = Math.max(0, ...values);
  const xOf = (i: number) => (n <= 1 ? W / 2 : (i / (n - 1)) * W);
  const yOf = (v: number) => (max === 0 ? H - 1 : H - 1 - (v / max) * (H - 4));
  const line = values.map((v, i) => `${i === 0 ? "M" : "L"}${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`).join(" ");
  const area = n < 2 ? "" : `${line} L${xOf(n - 1).toFixed(1)},${H} L${xOf(0).toFixed(1)},${H} Z`;
  return (
    <Box data-testid={testId} role="img" aria-label={label} dir="ltr" sx={{ width: "100%", height }}>
      {n > 0 && (
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" width="100%" height="100%" aria-hidden="true">
          {area !== "" && <path d={area} fill={color} fillOpacity={0.12} stroke="none" />}
          <path data-testid={`${testId}-line`} d={line} fill="none" stroke={color} strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
        </svg>
      )}
    </Box>
  );
}

export default Sparkline;
