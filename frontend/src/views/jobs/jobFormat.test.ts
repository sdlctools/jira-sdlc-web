import { describe, expect, it } from "vitest";

import type { RunAsk, RunEntry } from "../../api/setup";
import { ASK_DEFAULTS } from "../../test/runs";
import { askSummary, linesOf, linesOnce, runState } from "./jobFormat";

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

describe("askSummary", () => {
  const ask = (over: Partial<RunAsk>): RunAsk => ({
    ...ASK_DEFAULTS, id: 1, kind: "permission", status: "pending", tool_use_id: "t1", tool_name: "Bash", input: {},
    questions: [], answers: [], reply: "", note: "", decided_by: "", decided_at: null, expires_at: null, created: "2026-12-01T10:00:00Z", ...over,
  });

  it("says a question by its first question's text, else its header", () => {
    const q = (question: string, header: string) => ({ id: "q", header, question, multi: false, options: [] });
    expect(askSummary(ask({ kind: "question", tool_name: "AskUserQuestion", questions: [q("Which base?\nMore.", "Base"), q("Second?", "Two")] })))
      .toEqual({ tool: null, text: "Which base?" });
    expect(askSummary(ask({ kind: "question", questions: [q("", "Base")] }))).toEqual({ tool: null, text: "Base" });
  });

  it("says a permission by its tool and the call's description, else its command or file path", () => {
    expect(askSummary(ask({ input: { command: "yarn test:run", description: "Run the tests" } }))).toEqual({ tool: "Bash", text: "Run the tests" });
    expect(askSummary(ask({ input: { command: "yarn lint\nyarn build" } }))).toEqual({ tool: "Bash", text: "yarn lint" });
    expect(askSummary(ask({ tool_name: "Write", input: { file_path: "/src/a.ts", content: "x" } }))).toEqual({ tool: "Write", text: "/src/a.ts" });
    expect(askSummary(ask({ tool_name: "mcp__x__y", input: { n: 3 } }))).toEqual({ tool: "mcp__x__y", text: "" });
  });
});
