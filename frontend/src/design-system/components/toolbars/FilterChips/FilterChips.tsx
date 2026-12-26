import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";

import { visuallyHidden } from "../../a11y";

/** One value to filter by: its words, and how many rows have it. */
export type FilterChipOption = {
  value: string;
  label: string;
  /** Shown after the label. Absent, the chip is its label alone. */
  count?: number;
};

export type FilterChipsProps = {
  /** The values the filter is on. */
  value: readonly string[];
  /** The next set, in the options' order: a chip adds its value or takes it off. */
  onChange: (value: string[]) => void;
  options: readonly FilterChipOption[];
  /** What a count counts, read after it and not shown ("open items"). */
  countLabel?: string;
  /** The group's accessible name ("Filter by tag"). */
  ariaLabel: string;
  /** The group's test id; each chip is `<testId>-<value>`. */
  testId: string;
};

/**
 * **A filter of several values, each a chip with its count**: a row of
 * toggles over a list, wrapping. A chip is a button, `aria-pressed` while its
 * value is on, filled and outlined otherwise, so the colour is never the only
 * signal a screen reader needs; its words take their own direction. Whether
 * several chosen values mean any of them or all is the caller's to say, in
 * `ariaLabel`.
 */
function FilterChips({ value, onChange, options, countLabel, ariaLabel, testId }: FilterChipsProps) {
  return (
    <Box role="group" aria-label={ariaLabel} data-testid={testId} sx={{ display: "flex", flexWrap: "wrap", gap: 0.75 }}>
      {options.map((option) => {
        const on = value.includes(option.value);
        return (
          <Chip
            key={option.value}
            component="button"
            type="button"
            size="small"
            variant={on ? "filled" : "outlined"}
            color={on ? "primary" : "default"}
            aria-pressed={on}
            onClick={() => onChange(options.filter((o) => (o.value === option.value ? !on : value.includes(o.value))).map((o) => o.value))}
            data-testid={`${testId}-${option.value}`}
            label={
              <>
                <bdi>{option.label}</bdi>
                {option.count !== undefined && (
                  <>
                    {" "}
                    <Box component="span" dir="ltr" sx={{ fontVariantNumeric: "tabular-nums", fontWeight: 700 }}>{option.count}</Box>
                    {countLabel !== undefined && <>{" "}<Box component="span" sx={visuallyHidden}>{countLabel}</Box></>}
                  </>
                )}
              </>
            }
          />
        );
      })}
    </Box>
  );
}

export default FilterChips;
