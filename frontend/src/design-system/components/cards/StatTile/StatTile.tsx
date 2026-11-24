import type { ReactNode } from "react";
import Box from "@mui/material/Box";
import Card from "@mui/material/Card";
import CardActionArea from "@mui/material/CardActionArea";
import Typography from "@mui/material/Typography";

import type { VisibleLabel } from "../../a11y";
import { linkProps, type LinkTarget } from "../../link";

export type StatTileProps = {
  /** What is counted ("Turns"). */
  label: VisibleLabel;
  /** The figure ("9", "1 h 33 m"): a token, so read left to right in every language. */
  value: ReactNode;
  /** Under the figure: its breakdown (badges with counts) or a line about it. */
  detail?: ReactNode;
  /** Open what it counts — or give a `link`. With neither, the tile is not a control. */
  onOpen?: () => void;
  link?: LinkTarget;
  /** The tile's test id; the parts are `-open` (the action area), `-value` and `-detail`. */
  testId: string;
};

/**
 * **One figure on a dashboard** — an outlined card: what is counted in a
 * small line, the figure large under it, and an optional breakdown below.
 * Given `onOpen` or a `link`, the whole tile is one action area (a button or a
 * link named by its contents), the way into the rows it counts.
 */
function StatTile({ label, value, detail, onOpen, link, testId }: StatTileProps) {
  const body = (
    <>
      <Typography variant="caption" component="p" sx={{ color: "text.secondary" }}>
        {label}
      </Typography>
      <Typography variant="h5" component="p" data-testid={`${testId}-value`}>
        <span dir="ltr">{value}</span>
      </Typography>
      {detail !== undefined && (
        <Box data-testid={`${testId}-detail`} sx={{ mt: 1, display: "flex", flexWrap: "wrap", alignItems: "center", columnGap: 1.5, rowGap: 0.5 }}>
          {detail}
        </Box>
      )}
    </>
  );
  const opens = onOpen !== undefined || link !== undefined;
  return (
    <Card variant="outlined" data-testid={testId} sx={{ height: "100%" }}>
      {opens ? (
        <CardActionArea
          onClick={onOpen}
          data-testid={`${testId}-open`}
          sx={{ display: "block", p: 1.5, height: "100%" }}
          {...linkProps(link)}
        >
          {body}
        </CardActionArea>
      ) : (
        <Box sx={{ p: 1.5 }}>{body}</Box>
      )}
    </Card>
  );
}

export default StatTile;
