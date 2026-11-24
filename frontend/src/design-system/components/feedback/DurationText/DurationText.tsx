import { useEffect, useState } from "react";
import Typography from "@mui/material/Typography";

import { formatDuration } from "./formatDuration";

export type DurationTextProps = {
  start: number;
  /** `null`: still going; counts up to `now`. */
  end: number | null;
  /** The clock for `end: null`. Given: shown as is (tests, replay). Absent: Date.now(), re-rendered every second. */
  now?: number;
  testId: string;
};

/**
 * **How long something took, or has taken so far** — a `<time>` whose
 * words are {@link formatDuration} of `end − start`. While `end` is `null`
 * and no `now` is given it counts up from `Date.now()`, re-rendered every
 * second (the interval is cleared on unmount, and never started when `end`
 * or `now` is given). The numbers are data, never translated.
 */
function DurationText({ start, end, now, testId }: DurationTextProps) {
  const ticking = end === null && now === undefined;
  const [liveNow, setLiveNow] = useState(() => Date.now());

  useEffect(() => {
    if (!ticking) return;
    const id = setInterval(() => setLiveNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [ticking]);

  const effectiveEnd = end ?? now ?? liveNow;
  const ms = effectiveEnd - start;
  const totalSeconds = Math.max(0, Math.floor(ms / 1000));

  return (
    <Typography component="time" variant="body2" dir="ltr" dateTime={`PT${totalSeconds}S`} data-testid={testId} sx={{ whiteSpace: "nowrap" }}>
      {formatDuration(ms)}
    </Typography>
  );
}

export default DurationText;
