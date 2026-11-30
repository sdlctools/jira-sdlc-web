import { describe, expect, it } from "vitest";

import type { RunEntry } from "../../api/setup";
import { linesOf, linesOnce, runState } from "./jobFormat";

describe("linesOf", () => {
  it("draws a tile's lines: words, tool calls and results, never a lone bracket, the final result only when it failed", () => {
    const entries: RunEntry[] = [
      { kind: "system", text: "init" },
      { kind: "text", text: "\nReading the plan.\nMore." },
      { kind: "tool", id: "t1", name: "Bash", summary: "jsw job show 1" },
      { kind: "tool_result", id: "t1", is_error: false, text: "{\n  \"id\": 1,\n}" },
      { kind: "tool_result", id: "t2", is_error: true, text: "exit 5: refused" },
      { kind: "result", text: "Reading the plan.", is_error: false, cost_usd: 0.1, turns: 3 },
    ];
    expect(linesOf(entries).map((l) => [l.kind, l.text])).toEqual([
      ["text", "Reading the plan."], ["tool", "Bash: jsw job show 1"], ["result", "\"id\": 1,"], ["error", "exit 5: refused"],
    ]);
  });

  it("draws a log's lines once per read of it", () => {
    const entries: RunEntry[] = [{ kind: "text", text: "One." }];
    expect(linesOnce(entries)).toBe(linesOnce(entries));
    expect(linesOnce([...entries])).not.toBe(linesOnce(entries));
  });

  it("says a running run that waits on a card is waiting, a queued one idle", () => {
    expect(runState({ status: "running", waiting: 1 })).toBe("waiting");
    expect(runState({ status: "queued", waiting: 0 })).toBe("idle");
    expect(runState({ status: "failed", waiting: 0 })).toBe("failed");
  });
});
