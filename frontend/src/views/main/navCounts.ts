import { useEffect, useState } from "react";

import { listWaitingQuestions } from "../../api/ideas";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";

/** The counts a sidebar entry can show beside its name (`NavItem.count`). */
export const NAV_COUNTS = ["waiting"] as const;
export type NavCountId = (typeof NAV_COUNTS)[number];
/** Each count; null while unread or when it couldn't be read (unmeasured is not zero: nothing is shown). */
export type NavCounts = Record<NavCountId, number | null>;

/** How often the count is read while the event stream is down (never while it is up, or the tab hidden). */
export const NAV_COUNT_POLL_MS = 60_000;

/**
 * **The sidebar's counts** (JSW-53): `waiting`, the open questions on ideas across every project (Waiting on you). Read
 * once, then again on every `idea.*` event (any project's); polled only while the stream is down.
 */
export function useNavCounts(): NavCounts {
  const [waiting, setWaiting] = useState<number | null>(null);
  const read = () => void listWaitingQuestions().then((answer) => setWaiting(answer.count), () => setWaiting(null));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(read, []);
  useEventRefresh(ofFamilies(["idea."]), read, { active: true, fallbackMs: NAV_COUNT_POLL_MS });
  return { waiting };
}
