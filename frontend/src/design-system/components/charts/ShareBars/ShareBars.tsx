import { useTheme } from "@mui/material/styles";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import { seriesColor } from "../seriesColor";

export type ShareBarsItem = {
  id: string;
  /** The share's name, as written (a project's name, a status). */
  label: string;
  value: number;
  /** 0–100. */
  percent: number;
  /** A series slot: the bar's colour. Absent, the primary colour. */
  slot?: number;
};

export type ShareBarsProps = {
  items: readonly ShareBarsItem[];
  /** The list's accessible name ("Issues by project"). */
  label: string;
  /** A value as text. Default: the number in the page's digits. */
  formatValue?: (value: number) => string;
  testId: string;
};

/**
 * **A whole split into shares** — one row per share: its name, its value and
 * percentage, and a bar as long as its share, largest first as given. A list
 * named by `label`; every figure is text, so nothing is only drawn.
 * Domain-free.
 */
function ShareBars({ items, label, formatValue = (v) => v.toLocaleString(), testId }: ShareBarsProps) {
  const theme = useTheme();
  const primary = theme.vars?.palette.primary.main ?? theme.palette.primary.main;
  return (
    <Box component="ul" aria-label={label} data-testid={testId} sx={{ m: 0, p: 0, listStyle: "none", display: "flex", flexDirection: "column", gap: 1 }}>
      {items.map((item) => (
        <Box component="li" key={item.id} data-testid={`${testId}-row-${item.id}`}>
          <Box sx={{ display: "flex", justifyContent: "space-between", gap: 1 }}>
            <Typography variant="body2" dir="auto" noWrap>
              {item.label}
            </Typography>
            <Typography variant="body2" dir="ltr" sx={{ color: "text.secondary", fontVariantNumeric: "tabular-nums", flexShrink: 0 }}>
              {formatValue(item.value)} · {item.percent.toFixed(0)}%
            </Typography>
          </Box>
          <Box aria-hidden="true" sx={{ mt: 0.5, height: 6, borderRadius: 3, bgcolor: "action.hover", overflow: "hidden" }}>
            <Box sx={{ height: "100%", width: `${Math.max(0, Math.min(100, item.percent))}%`, bgcolor: item.slot === undefined ? primary : seriesColor(theme, item.slot) }} />
          </Box>
        </Box>
      ))}
    </Box>
  );
}

export default ShareBars;
