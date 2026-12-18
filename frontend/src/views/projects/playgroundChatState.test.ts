import { describe, expect, it } from "vitest";

import { groupByFolder, kindOf } from "./playgroundFormat";
import { sessionStarts, shortSession } from "./playgroundChatState";

describe("a playground chat's sessions", () => {
  it("marks the first turn of each session, skipping turns with none", () => {
    const turns = [
      { id: 1, session_id: "aaaa-1" }, { id: 2, session_id: "aaaa-1" }, { id: 3, session_id: "" },
      { id: 4, session_id: "bbbb-2" }, { id: 5, session_id: "bbbb-2" }, { id: 6, session_id: "aaaa-1" },
    ];
    expect([...sessionStarts(turns)]).toEqual([1, 4, 6]);
    expect([...sessionStarts([{ id: 1, session_id: "" }])]).toEqual([]);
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
