/** What the run panels read of how a run goes on (`SetupRun.go_on`, the server's rule): never a rule of their own. */
import { useState } from "react";

import type { SetupRun } from "../../api/setup";

/** What a finished run is asked when it is told to go on and nothing is written (a conversion that finished without
 * converting): claude reads it, so it is the same words in every language. */
export const GO_ON = "Fixed, go on";

/** What is written to go on with run `run`, not sent yet: it is that run's only, so a newer run starts with none. */
export type GoOnDraft = { run: number; text: string };

/** Whether a run stopped short of its end, by the server's rule (`SetupRun.go_on`): its box says what happened and offers its
 * way on. One stopped on the usage limit has its own notice, unless it is an earlier run that did. */
export const stoppedShort = (run: SetupRun) =>
  run.go_on !== null && (run.go_on.how === "continue" || run.go_on.how === "start" || (run.go_on.how === "resume" && run.outcome !== "limit_stopped"));

const DAY_MS = 24 * 3600_000;

/** Whether what a run had started in the background is still worth a word: it can go on, so its worktree is there, and it ended
 * within the last day. */
export const mayStillRun = (run: SetupRun, now: number) =>
  run.go_on !== null && run.go_on.refused === "" && run.finished !== null && now - Date.parse(run.finished) < DAY_MS;

/** What `run` was to say and never did, since it ended before it had a conversation: it is in the field already. */
const undelivered = (run: SetupRun) =>
  run.go_on !== null && run.go_on.from !== null && run.go_on.from !== run.id && run.limit_resume !== true ? run.note : "";

/** What is written in Continue's field, and how it changes: kept here, or by the screen (`kept`) while the panel is off it. */
export function useGoOnDraft(run: SetupRun | null, kept?: { draft: GoOnDraft | null; onDraft: (draft: GoOnDraft) => void }): [string, (text: string) => void] {
  const [own, setOwn] = useState<GoOnDraft | null>(null);
  const draft = kept === undefined ? own : kept.draft;
  const text = run === null ? "" : draft?.run === run.id ? draft.text : undelivered(run);
  return [text, (next) => { if (run !== null) (kept?.onDraft ?? setOwn)({ run: run.id, text: next }); }];
}
