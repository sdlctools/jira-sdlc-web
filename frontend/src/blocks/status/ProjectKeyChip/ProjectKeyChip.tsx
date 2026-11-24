import Chip from "@mui/material/Chip";
import { useTheme } from "@mui/material/styles";

import { seriesColor } from "../../../design-system/components/charts";

export type ProjectKeyChipProps = {
  /** The board's key ("JST"): a token, read left to right. */
  projectKey: string;
  /** The project's name, read in place of the letters and shown on hover. */
  name: string;
  /** The project's series slot (`lib/workspace/projectSlots.ts`); absent, a neutral chip. */
  slot?: number;
  testId: string;
};

/**
 * **A project's key as an outlined chip** in the project's own colour — the same colour its line
 * has in every chart. Named by the project's name; the colour is never the only signal (the key
 * is text).
 */
function ProjectKeyChip({ projectKey, name, slot, testId }: ProjectKeyChipProps) {
  const theme = useTheme();
  const color = slot === undefined ? undefined : seriesColor(theme, slot);
  return (
    <Chip
      size="small"
      variant="outlined"
      label={<span dir="ltr">{projectKey}</span>}
      title={name}
      aria-label={name}
      data-testid={testId}
      sx={{ fontWeight: 700, fontFamily: theme.typography.fontFamilyMonospace, ...(color !== undefined && { color, borderColor: color }) }}
    />
  );
}

export default ProjectKeyChip;
