import { useCallback, useEffect, useState } from "react";

import { listLoginRequests, type LoginRequest } from "../../api/loginRequests";
import { LOGIN_REQUESTS_POLL_MS } from "../shared/pollPeriods";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import { useIsStaff } from "./AuthProvider";

/** A request's page. */
export const allowPath = (id: string) => `/allow/${id}`;

/**
 * **The sign-in requests waiting for the user** (backlog item 49), oldest first: `null` while unread or when they
 * couldn't be read, `[]` without a staff user, who alone answers them. Read again on every `agent.login_*` event, when
 * the first of them ends, and polled only while the stream is down.
 */
export function useLoginRequests(): LoginRequest[] | null {
  const staff = useIsStaff();
  const [requests, setRequests] = useState<LoginRequest[] | null>(null);
  const read = useCallback(() => {
    if (staff) void listLoginRequests().then((answer) => setRequests(answer.requests), () => setRequests(null));
  }, [staff]);
  useEffect(read, [read]);
  useEventRefresh(ofFamilies(["agent.login_"]), read, { active: staff, fallbackMs: LOGIN_REQUESTS_POLL_MS });
  const nextEnd = requests === null || requests.length === 0 ? null : Math.min(...requests.map((r) => r.ends_in_s));
  useEffect(() => {
    if (nextEnd === null) return;
    const timer = setTimeout(read, (nextEnd + 1) * 1000);
    return () => clearTimeout(timer);
  }, [nextEnd, requests, read]);
  return staff ? requests : [];
}
