/** A playground chat's (JSW-124) pure parts: where sessions start, how ids show, how far turns are clamped. */

/** How a turn folds: its message and reply clamped (px; a line of dense text is about 20), the latest turn's message
 * later; the steps of a transcript opened in full, and of the latest turn's while it works or when it ended with no reply. */
export const TURN_CLAMP = { message: 84, latestMessage: 240, reply: 230, steps: 10, liveSteps: 6 } as const;

/** A session id as shown: its first block (`9914df6d`); the whole one goes on hover. */
export const shortSession = (id: string) => id.split("-")[0].slice(0, 8);

/** Where a sentence's session id goes, so the id is drawn as machine text inside the translated words. */
export const ID_MARK = "\u0000";

/**
 * The turns that start a session the chat hadn't run in before them (their ids): the first turn with a session, then
 * each whose session differs from the last one seen. A turn with no session yet (queued, or failed before claude
 * started) starts none.
 */
export function sessionStarts(turns: readonly { id: number; session_id: string }[]): Set<number> {
  const starts = new Set<number>();
  let last: string | null = null;
  for (const turn of turns) {
    if (turn.session_id === "") continue;
    if (turn.session_id !== last) starts.add(turn.id);
    last = turn.session_id;
  }
  return starts;
}
