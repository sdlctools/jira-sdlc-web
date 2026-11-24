import { describe, expect, it } from "vitest";

import { isDone, jiraState } from "./jiraStatus";

describe("jiraState", () => {
  it.each([
    ["Done", "done"],
    ["In Review", "waiting"],
    ["In Progress", "running"],
    ["Selected for Development", "running"],
    ["To Do", "idle"],
    ["Backlog", "idle"],
    ["Won't Do", "cancelled"],
  ])("%s → %s", (status, state) => expect(jiraState(status)).toBe(state));

  it("counts done and cancelled as finished", () => {
    expect(isDone("Done")).toBe(true);
    expect(isDone("Cancelled")).toBe(true);
    expect(isDone("In Review")).toBe(false);
  });
});
