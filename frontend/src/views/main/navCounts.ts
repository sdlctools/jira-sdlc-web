import { useEffect, useState } from "react";

import { listWaitingQuestions } from "../../api/ideas";
import { listJobsIn } from "../../api/jobs";
import { listWaitingMachineJobs } from "../../api/machineJobs";
import { useLoginRequests } from "../auth/useLoginRequests";
import { NAV_COUNT_POLL_MS } from "../shared/pollPeriods";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";

/** The counts a sidebar entry can show beside its name (`NavItem.count`). */
export const NAV_COUNTS = ["waiting"] as const;
export type NavCountId = (typeof NAV_COUNTS)[number];
/** Each count; null while unread or when it couldn't be read (unmeasured is not zero: nothing is shown). */
export type NavCounts = Record<NavCountId, number | null>;

/**
 * **The sidebar's counts** (JSW-53): `waiting`, what waits on the user across every project (Waiting on you): the open
 * questions on ideas, the jobs whose plan card waits (JSW-62), the jobs of version 2 whose card does and, for staff, the
 * sessions asking to sign in (backlog item 49). Read once, then again on every `idea.*`, `job.*`, `machine_job.*` or
 * `machine_card.*` event (any project's; the requests on `agent.login_*`, useLoginRequests); polled only while the
 * stream is down. Null when any couldn't be read.
 */
export function useNavCounts(): NavCounts {
  const [waiting, setWaiting] = useState<number | null>(null);
  const read = () => void Promise.all([listWaitingQuestions(), listJobsIn(["plan_ready"]), listWaitingMachineJobs()])
    .then(([questions, plans, cards]) => setWaiting(questions.count + plans.jobs.length + cards.jobs.length), () => setWaiting(null));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(read, []);
  useEventRefresh(ofFamilies(["idea.", "job.", "machine_job.", "machine_card."]), read, { active: true, fallbackMs: NAV_COUNT_POLL_MS });
  const asking = useLoginRequests();
  return { waiting: waiting === null || asking === null ? null : waiting + asking.length };
}
