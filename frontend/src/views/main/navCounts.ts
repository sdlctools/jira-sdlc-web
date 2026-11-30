import { useEffect, useState } from "react";

import { listWaitingQuestions } from "../../api/ideas";
import { listJobsIn } from "../../api/jobs";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";

/** The counts a sidebar entry can show beside its name (`NavItem.count`). */
export const NAV_COUNTS = ["waiting"] as const;
export type NavCountId = (typeof NAV_COUNTS)[number];
/** Each count; null while unread or when it couldn't be read (unmeasured is not zero: nothing is shown). */
export type NavCounts = Record<NavCountId, number | null>;

/** How often the count is read while the event stream is down (never while it is up, or the tab hidden). */
export const NAV_COUNT_POLL_MS = 60_000;

/**
 * **The sidebar's counts** (JSW-53): `waiting`, what waits on the user across every project (Waiting on you): the open
 * questions on ideas and the jobs whose plan card waits (JSW-62). Read once, then again on every `idea.*` or `job.*`
 * event (any project's); polled only while the stream is down. Null when either couldn't be read.
 */
export function useNavCounts(): NavCounts {
  const [waiting, setWaiting] = useState<number | null>(null);
  const read = () => void Promise.all([listWaitingQuestions(), listJobsIn(["plan_ready"])])
    .then(([questions, plans]) => setWaiting(questions.count + plans.jobs.length), () => setWaiting(null));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(read, []);
  useEventRefresh(ofFamilies(["idea.", "job."]), read, { active: true, fallbackMs: NAV_COUNT_POLL_MS });
  return { waiting };
}
