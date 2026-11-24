import { useEffect, useState } from "react";

import { refusalText } from "../../api/client";
import { getActions, requestAction, type SetupAction, type SetupActionKind } from "../../api/setup";

/** How often a queued or running action is asked again. */
export const ACTION_POLL_MS = 3000;

/**
 * **One kind of setup action, followed**: the latest one, `start()` to queue it (after the
 * screen's confirm), and while it is queued or running the server is asked again. `onFinished`
 * runs once when a run this hook watched ends.
 */
export function useSetupAction(slug: string, kind: SetupActionKind, initial: SetupAction | null, onFinished?: (action: SetupAction) => void) {
  const [action, setAction] = useState(initial);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const live = action?.status === "queued" || action?.status === "running";

  useEffect(() => {
    if (!live) return;
    const timer = setInterval(() => {
      getActions(slug).then((all) => {
        const next = all[kind];
        setAction(next);
        if (next !== null && (next.status === "done" || next.status === "failed")) onFinished?.(next);
      }, () => undefined);
    }, ACTION_POLL_MS);
    return () => clearInterval(timer);
    // `onFinished` is a fresh closure each render; the poll restarts only when liveness changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [live, slug, kind]);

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
