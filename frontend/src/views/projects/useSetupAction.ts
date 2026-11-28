import { useEffect, useRef, useState } from "react";

import { refusalText } from "../../api/client";
import { getActions, requestAction, type SetupAction, type SetupActionKind } from "../../api/setup";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";

/** How often a queued or running action is asked again, only while the event stream is down. */
export const ACTION_POLL_MS = 3000;

/**
 * **One kind of setup action, followed**: the latest one, `start()` to queue it (after the
 * screen's confirm), read again on the project's `setup_action.*` events (a poll while it is queued or running and the
 * event stream is down). `onFinished` runs once when a run this hook watched ends.
 */
export function useSetupAction(slug: string, kind: SetupActionKind, initial: SetupAction | null, onFinished?: (action: SetupAction) => void) {
  const [action, setAction] = useState(initial);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const live = action?.status === "queued" || action?.status === "running";

  // What this hook last saw live: only its end is a finish (an event read again later is not).
  const watching = useRef<number | null>(null);
  useEffect(() => {
    if (live && action !== null) watching.current = action.id;
  }, [live, action]);
  const read = () =>
    getActions(slug).then((all) => {
      const next = all[kind];
      setAction(next);
      if (next !== null && next.id === watching.current && (next.status === "done" || next.status === "failed")) {
        watching.current = null;
        onFinished?.(next);
      }
    }, () => undefined);
  useEventRefresh(ofFamilies(["setup_action."], slug), () => void read(), { active: live, fallbackMs: ACTION_POLL_MS });

  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      setAction(await requestAction(slug, kind));
    } catch (cause) {
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  return { action, live, error, busy, start };
}
