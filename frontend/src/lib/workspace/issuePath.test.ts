import { describe, expect, it } from "vitest";

import { issuePath } from "./issuePath";

describe("issuePath", () => {
  it("opens an epic's page for an Epic, a story's for a story, an issue's view for anything else", () => {
    expect(issuePath("JSW-84", "epic")).toBe("/epics/JSW-84");
    expect(issuePath("JSW-73", "story")).toBe("/stories/JSW-73");
    expect(issuePath("JSW-62", "issue")).toBe("/issues/JSW-62");
    // A kind not known (a parent the sync hasn't read): the issue's own view.
    expect(issuePath("JSW-1", "")).toBe("/issues/JSW-1");
    expect(issuePath("JSW-1", undefined)).toBe("/issues/JSW-1");
  });
});
