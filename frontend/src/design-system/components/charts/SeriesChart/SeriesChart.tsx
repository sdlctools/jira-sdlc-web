import { useId } from "react";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";


export type SeriesChartProps = {
  /** The values in order (a call's, a day's), drawn left to right. */
  values: readonly number[];
  /** The chart's accessible name ("Context size, call by call"). */
  label: string;
  /** What it shows in words, read with the name ("Grew from 20,103 to 394,377 tokens over 166 calls."). */
  description?: string;
  /** A value as text (the axis, the marks, the tooltips). Default: the number in the page's digits. */
  formatValue?: (value: number) => string;
  /** A point's tooltip ("Call 12 · 30,205 tokens"). Absent, its value. */
  pointTitle?: (index: number, value: number) => string;
  /** Mark the largest value with these words ("Peak"), when it is not the last one. */
  peakLabel?: string;
  /** The words beside the last value ("At the end"). Absent, the value alone. */
  endLabel?: string;
  /** The plot's height in px. Default 160. */
  height?: number;
  testId: string;
};

const W = 1000;
const H = 100;
/** Room above the largest value, so its mark and words fit. */
const HEADROOM = 0.85;

/**
 * **A series as a line over a shaded area** — how a figure grew, value after
 * value: zero at the bottom, the largest value's gridline and figure at the
 * top, the last value marked with its figure (and `endLabel`), the largest
 * marked too when it came earlier (`peakLabel`), each point's figure as a
 * tooltip. Drawn left to right in every language (a series reads in its
 * order). An image to a screen reader: its `label` and `description`.
 * Domain-free: the values and the words are the caller's.
 */
function SeriesChart({ values, label, description, formatValue = (v) => v.toLocaleString(), pointTitle, peakLabel, endLabel, height = 160, testId }: SeriesChartProps) {
  const descriptionId = useId();
  const n = values.length;
  const max = Math.max(0, ...values);
  const scale = max === 0 ? 0 : (H * HEADROOM) / max;
  const xOf = (i: number) => (n <= 1 ? W / 2 : (i / (n - 1)) * W);
  const yOf = (v: number) => H - v * scale;
  /** A point's place in percent of the plot, for the marks drawn over it. */
  const at = (i: number) => ({ insetInlineStart: `${(xOf(i) / W) * 100}%`, top: `${(yOf(values[i]!) / H) * 100}%` });
  const line = values.map((v, i) => `${i === 0 ? "M" : "L"}${xOf(i).toFixed(2)},${yOf(v).toFixed(2)}`).join(" ");
  const area = n === 0 ? "" : `${line} L${xOf(n - 1).toFixed(2)},${H} L${xOf(0).toFixed(2)},${H} Z`;
  const last = n - 1;
  const peak = values.indexOf(max);
  const showPeak = peakLabel !== undefined && n > 1 && peak !== last && values[last] !== max;
  const dot = { position: "absolute", width: 10, height: 10, borderRadius: "50%", transform: "translate(-50%, -50%)", bgcolor: "primary.main", border: 2, borderColor: "background.paper" } as const;
  const tag = { position: "absolute", px: 0.75, borderRadius: 0.5, bgcolor: "background.paper", whiteSpace: "nowrap", fontVariantNumeric: "tabular-nums" } as const;
  return (
    <Box
      data-testid={testId}
      role="img"
      aria-label={label}
      {...(description !== undefined ? { "aria-describedby": descriptionId } : {})}
      dir="ltr"
      sx={{ height, px: 0.75, color: "primary.main", "& .series-grid": { color: "divider" } }}
    >
      {description !== undefined && <Box id={descriptionId} hidden>{description}</Box>}
      {/* The plot, inset so the marks at its ends stay inside the box (no sideways scroll). */}
      <Box sx={{ position: "relative", height: "100%" }}>
      <Box component="svg" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true" sx={{ position: "absolute", inset: 0, width: "100%", height: "100%", overflow: "visible" }}>
        <g className="series-grid">
          <line x1={0} x2={W} y1={H} y2={H} stroke="currentColor" vectorEffect="non-scaling-stroke" />
          {max > 0 && <line x1={0} x2={W} y1={yOf(max)} y2={yOf(max)} stroke="currentColor" strokeDasharray="4 4" vectorEffect="non-scaling-stroke" />}
        </g>
        {n > 0 && <path d={area} fill="currentColor" fillOpacity={0.12} stroke="none" />}
        {n > 0 && <path d={line} fill="none" stroke="currentColor" strokeWidth={2} vectorEffect="non-scaling-stroke" data-testid={`${testId}-line`} />}
        {values.map((v, i) => (
          <rect key={i} x={xOf(i) - W / Math.max(n, 1) / 2} y={0} width={W / Math.max(n, 1)} height={H} fill="transparent" data-testid={`${testId}-point`}>
            <title>{pointTitle ? pointTitle(i, v) : formatValue(v)}</title>
          </rect>
        ))}
      </Box>
      {max > 0 && (
        <Typography variant="caption" aria-hidden="true" sx={{ ...tag, insetInlineStart: 0, top: `${(yOf(max) / H) * 100}%`, transform: "translateY(-100%)", color: "text.secondary" }}>
          {formatValue(max)}
        </Typography>
      )}
      <Typography variant="caption" aria-hidden="true" sx={{ ...tag, insetInlineStart: 0, bottom: 0, color: "text.secondary" }}>{formatValue(0)}</Typography>
      {showPeak && (
        <>
          <Box aria-hidden="true" sx={{ ...dot, ...at(peak) }} data-testid={`${testId}-peak`} />
          <Typography variant="caption" aria-hidden="true" sx={{ ...tag, ...at(peak), transform: "translate(-50%, -130%)", color: "text.primary" }}>
            {`${peakLabel} · ${formatValue(max)}`}
          </Typography>
        </>
      )}
      {n > 0 && (
        <>
          <Box aria-hidden="true" sx={{ ...dot, ...at(last) }} data-testid={`${testId}-end`} />
          <Typography variant="caption" aria-hidden="true" data-testid={`${testId}-end-label`} sx={{ ...tag, ...at(last), transform: "translate(-100%, -130%)", color: "text.primary", fontWeight: 600 }}>
            {endLabel !== undefined ? `${endLabel} · ${formatValue(values[last]!)}` : formatValue(values[last]!)}
          </Typography>
        </>
      )}
      </Box>
    </Box>
  );
}

export default SeriesChart;
