import { describe, expect, it } from "vitest";

import { groupByFolder, kindOf } from "./playgroundFormat";
import { modelText, shortSession, unsent } from "./playgroundChatState";

describe("a playground's chat", () => {
  it("says a model as people do, and one of another shape as it is", () => {
    const said = (model: string, effort = "") => modelText({ model, effort });
    expect(said("claude-opus-5-6", "high")).toBe("Opus 5.6, high");
    expect(said("claude-sonnet-5")).toBe("Sonnet 5");
    expect(said("claude-haiku-4-5-20251001")).toBe("Haiku 4.5");
    expect(said("claude-opus-4-20250514")).toBe("Opus 4");
    expect(said("claude-opus-5-6[1m]", "max")).toBe("Opus 5.6 1M, max");
    expect(said("opus", "high")).toBe("Opus, high");
    expect(said("arn:aws:bedrock/x-1", "low")).toBe("arn:aws:bedrock/x-1, low");
    expect(said("", "high")).toBe("");
  });

  it("takes out of the field what was sent, and nothing typed since", () => {
    expect(unsent("Go on.", "Go on.")).toBe("");
    expect(unsent("Go on.\nAnd this.", "Go on.")).toBe("And this.");
    expect(unsent("Go right on.", "Go on.")).toBe("Go right on.");
  });

  it("shows a session's first block", () => {
    expect(shortSession("9914df6d-0c34-4de8-adb2-398a5158a25b")).toBe("9914df6d");
    expect(shortSession("5e1d")).toBe("5e1d");
  });
});

describe("a playground's changed files", () => {
  it("reads each status's kind", () => {
    expect(["A", "M", "D", "R100", "??", "m"].map(kindOf)).toEqual(["A", "M", "D", "R", "?", "M"]);
  });

  it("groups files by top-level folder, the top level first, then by name", () => {
    const files = [{ path: "web/a.ts" }, { path: "README.md" }, { path: "api/x/y.py" }, { path: "web/b.ts" }];
    expect(groupByFolder(files)).toEqual([
      { folder: "", files: [{ path: "README.md" }] },
      { folder: "api", files: [{ path: "api/x/y.py" }] },
      { folder: "web", files: [{ path: "web/a.ts" }, { path: "web/b.ts" }] },
    ]);
  });
});
