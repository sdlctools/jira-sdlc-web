import type { TranscriptEntry } from "../../api/types";

type ToolResult = Extract<TranscriptEntry, { kind: "tool_result" }>;
/** An entry as drawn: a call carries its result (joined by id), and a result whose call isn't here stands alone. */
export type Row = { entry: Exclude<TranscriptEntry, ToolResult>; result?: ToolResult } | { entry: ToolResult; result?: undefined };

/** A transcript's entries as rows: each result joined to its call by id (it can come in a later read than the call),
 *  and the end without its text when that only repeats the last message. */
export function joinResults(entries: TranscriptEntry[]): Row[] {
  const rows: Row[] = [];
  const calls = new Map<string, Row>();
  let lastText = "";
  for (const entry of entries) {
    if (entry.kind === "text") lastText = entry.text.trim();
    // Claude's result repeats its last message: the end, without the same text twice.
    if (entry.kind === "result" && entry.text.trim() !== "" && entry.text.trim() === lastText) {
      rows.push({ entry: { ...entry, text: "" } });
      continue;
    }
    if (entry.kind === "tool_result") {
      const call = entry.id !== "" ? calls.get(entry.id) : undefined;
      if (call !== undefined) call.result = entry;
      else rows.push({ entry });
      continue;
    }
    const row: Row = { entry };
    if (entry.kind === "tool" && entry.id !== "") calls.set(entry.id, row);
    rows.push(row);
  }
  return rows;
}
