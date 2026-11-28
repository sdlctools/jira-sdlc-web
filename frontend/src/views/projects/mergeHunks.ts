/**
 * **The conflict hunks of a merge result** (JSW-34): git's markers in the file the merge left, read as the user edits
 * it. A hunk is `<<<<<<< ours` … (`||||||| base` …) `=======` … `>>>>>>> theirs`, each marker at a line's start, the base
 * part only with `merge.conflictStyle=diff3` or `zdiff3`. Taking a side replaces the hunk's lines with that side's, so
 * the text around it, edited or not, stays as it is. A marker line left without its partners isn't a hunk: the server
 * refuses a result that still has one.
 */

export type Hunk = {
  /** Offsets in the text: the first marker's start, and the end of the last marker's line (its newline included). */
  start: number;
  end: number;
  /** The 1-based line of the first marker. */
  line: number;
  ours: string;
  /** Null without a base part (git's default conflict style). */
  base: string | null;
  theirs: string;
};

export type Take = "ours" | "theirs" | "both";

const START = /^<{7}(?: |$)/;
const BASE = /^\|{7}(?: |$)/;
const MIDDLE = /^={7}$/;
const END = /^>{7}(?: |$)/;

/** The hunks of `text`, in order. */
export function parseHunks(text: string): Hunk[] {
  const hunks: Hunk[] = [];
  // Each line with its offset and its newline, so a side's text is exactly its lines.
  const lines: { text: string; at: number; raw: string }[] = [];
  let at = 0;
  for (const raw of text.match(/[^\n]*\n|[^\n]+$/g) ?? []) {
    lines.push({ text: raw.replace(/\r?\n$/, ""), at, raw });
    at += raw.length;
  }
  let i = 0;
  while (i < lines.length) {
    if (!START.test(lines[i].text)) {
      i += 1;
      continue;
    }
    const first = i;
    let base = -1;
    let middle = -1;
    let end = -1;
    for (let j = i + 1; j < lines.length; j += 1) {
      const line = lines[j].text;
      if (START.test(line)) break; // another hunk opens before this one closed: this marker is no hunk
      if (BASE.test(line) && middle < 0 && base < 0) base = j;
      else if (MIDDLE.test(line) && middle < 0) middle = j;
      else if (END.test(line) && middle >= 0) {
        end = j;
        break;
      }
    }
    if (end < 0) {
      i += 1;
      continue;
    }
    const join = (from: number, to: number) => lines.slice(from, to).map((l) => l.raw).join("");
    hunks.push({
      start: lines[first].at,
      end: lines[end].at + lines[end].raw.length,
      line: first + 1,
      ours: join(first + 1, base >= 0 ? base : middle),
      base: base >= 0 ? join(base + 1, middle) : null,
      theirs: join(middle + 1, end),
    });
    i = end + 1;
  }
  return hunks;
}

/** What `hunk` becomes when taken: its ours, its theirs, or both (ours first). */
export function hunkTaken(hunk: Hunk, take: Take): string {
  const ours = hunk.ours;
  if (take === "ours") return ours;
  if (take === "theirs") return hunk.theirs;
  // Both: ours, then theirs, each ending its last line (a side without a final newline at the end of the file).
  return ours === "" || ours.endsWith("\n") ? ours + hunk.theirs : `${ours}\n${hunk.theirs}`;
}

/** `text` with `hunk` replaced by its ours, its theirs, or both (ours first). */
export function takeHunk(text: string, hunk: Hunk, take: Take): string {
  return text.slice(0, hunk.start) + hunkTaken(hunk, take) + text.slice(hunk.end);
}

/** The hunk the caret is in, else the next one after it (wrapping to the first), or `undefined` without hunks. */
export function hunkAt(hunks: Hunk[], caret: number): Hunk | undefined {
  return hunks.find((h) => caret >= h.start && caret < h.end) ?? hunks.find((h) => h.start >= caret) ?? hunks[0];
}

/** The next (`1`) or the previous (`-1`) hunk from the caret, wrapping around. */
export function stepHunk(hunks: Hunk[], caret: number, step: 1 | -1): Hunk | undefined {
  if (hunks.length === 0) return undefined;
  if (step === 1) return hunks.find((h) => h.start > caret) ?? hunks[0];
  const inside = hunks.findIndex((h) => caret >= h.start && caret < h.end);
  if (inside >= 0) return hunks[(inside - 1 + hunks.length) % hunks.length];
  return hunks.filter((h) => h.end <= caret).at(-1) ?? hunks[hunks.length - 1];
}
