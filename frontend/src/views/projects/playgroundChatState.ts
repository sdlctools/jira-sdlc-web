/** A playground chat's (JSW-124) pure parts: how far turns are clamped, how ids and models are shown, and what stays in
 * the composer once a message has gone. */

/** How a turn folds: its message and reply clamped (px; a line of dense text is about 20), the latest turn's message
 * later; the steps of a transcript opened in full, and of the latest turn's while it works or when it ended with no reply. */
export const TURN_CLAMP = { message: 84, latestMessage: 240, reply: 230, steps: 10, liveSteps: 6 } as const;

/** A session id as shown: its first block (`9914df6d`); the whole one goes on hover. */
export const shortSession = (id: string) => id.split("-")[0].slice(0, 8);

const capital = (word: string) => word.charAt(0).toUpperCase() + word.slice(1);

/** A model as people say it: `claude-opus-5-6` → "Opus 5.6", `claude-opus-5-6[1m]` → "Opus 5.6 1M", an alias `opus` →
 * "Opus"; a name of another shape as it is. */
export function modelName(model: string): string {
  const [, id, variant] = /^(.*?)(?:\[(\w+)\])?$/.exec(model) ?? [];
  const parts = /^(?:.*\bclaude-)?([a-z]+)(?:-(\d+)(?:-(\d{1,2}))?)?(?:-\d{8})?$/.exec(id ?? "");
  if (parts === null) return model;
  const [, family, major, minor] = parts;
  return [capital(family), ...(major === undefined ? [] : [minor === undefined ? major : `${major}.${minor}`]), ...(variant === undefined ? [] : [variant.toUpperCase()])].join(" ");
}

/** What answers, in people's words: "Opus 5.6, high"; "" when it is the CLI's own default. */
export const modelText = ({ model, effort }: { model: string; effort: string }) =>
  (model === "" ? "" : `${modelName(model)}${effort === "" ? "" : `, ${effort}`}`);

/** What stays in the message field once `sent` has gone: what was typed after it meanwhile. Words changed inside it can't
 * be told from it, so then all of it stays: nothing typed is lost. */
export const unsent = (now: string, sent: string) => (now.startsWith(sent) ? now.slice(sent.length).trimStart() : now);
