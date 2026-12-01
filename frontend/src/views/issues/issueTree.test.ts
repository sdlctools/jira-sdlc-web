import { describe, expect, it } from "vitest";

import type { Issue } from "../../api/types";
import { treeOf } from "./issueTree";

const issue = (key: string, parent_key = "", status = "To Do", summary = key) =>
  ({ key, parent_key, status, summary, project: "jsw", type: "Task", kind: "issue" }) as Issue;

// JSW-84, an epic holding JSW-62 and the story JSW-70, whose feature is JSW-71; JSW-90 on its own.
const ISSUES = [issue("JSW-84"), issue("JSW-62", "JSW-84"), issue("JSW-70", "JSW-84"), issue("JSW-71", "JSW-70", "To Do", "the tree view"), issue("JSW-90")];

describe("treeOf", () => {
  it("keeps every issue when nothing filters, none of them opened", () => {
    const tree = treeOf(ISSUES, () => true, false);
    expect(tree.issues.map((i) => i.key)).toEqual(ISSUES.map((i) => i.key));
    expect([tree.matched, tree.parents, tree.open]).toEqual([5, 0, undefined]);
  });

  it("keeps a match's story and epic above it, counted apart, and opens them while words are searched", () => {
    const tree = treeOf(ISSUES, (i) => i.summary.includes("tree"), true);
    expect(tree.issues.map((i) => i.key)).toEqual(["JSW-71", "JSW-70", "JSW-84"]);
    expect([tree.matched, tree.parents]).toEqual([1, 2]);
    expect([...(tree.open ?? [])].sort()).toEqual(["JSW-70", "JSW-84"]);
  });

  it("never counts a matching parent twice, and survives a parent loop", () => {
    const tree = treeOf(ISSUES, (i) => i.key === "JSW-84" || i.key === "JSW-62", false);
    expect(tree.issues.map((i) => i.key)).toEqual(["JSW-84", "JSW-62"]);
    expect([tree.matched, tree.parents]).toEqual([2, 0]);
    const loop = treeOf([issue("A-1", "A-2"), issue("A-2", "A-1")], (i) => i.key === "A-1", false);
    expect(loop.issues.map((i) => i.key)).toEqual(["A-1", "A-2"]);
  });
});
