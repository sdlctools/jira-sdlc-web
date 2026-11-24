import { describe, expect, it } from "vitest";

import { projectSlots } from "./projectSlots";

describe("projectSlots", () => {
  it("follows the workspace's slug order, not the order given", () => {
    const slot = projectSlots(["jst", "ced", "cta"]);
    expect([slot("ced"), slot("cta"), slot("jst")]).toEqual([0, 1, 2]);
    expect(slot("nope")).toBeUndefined();
  });
});
