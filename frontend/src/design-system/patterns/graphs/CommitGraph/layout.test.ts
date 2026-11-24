import { describe, expect, it } from "vitest";

import { assignColumns, branchNameFromMerge, layoutCommitGraph, TRUNK_LANE, type GraphCommit } from "./layout";

/** `c(id, parents, subject?)`: a commit whose short sha is its id. */
const c = (id: string, parents: string[] = [], subject = id, refs: string[] = []): GraphCommit => ({ id, sha: id, parents, refs, subject });

/*
  main: a ─ m1 ─────── m2
             \        /
  t-1:  b ─ (m1's 2nd parent)   t-2: d ─ e
  Newest first, as the API gives it.
*/
const HISTORY: GraphCommit[] = [
  c("m2", ["m1", "e"], "Merge t-2: Two"),
  c("e", ["d"]),
  c("d", ["m1"]),
  c("m1", ["a", "b"], "Merge t-1: One"),
  c("b", ["a"]),
  c("a"),
];

describe("assignColumns", () => {
  it("puts a commit one past its deepest parent, a root at 0, whatever the order", () => {
    const cols = assignColumns(HISTORY);
    expect(Object.fromEntries(cols)).toEqual({ a: 0, b: 1, m1: 2, d: 3, e: 4, m2: 5 });
    expect(Object.fromEntries(assignColumns([...HISTORY].reverse()))).toEqual(Object.fromEntries(cols));
  });

  it("ignores a parent outside the input", () => {
    expect(assignColumns([c("x", ["gone"])]).get("x")).toBe(0);
  });

  it("does not overflow on a long line", () => {
    const line = Array.from({ length: 5000 }, (_, i) => c(`n${i}`, i === 0 ? [] : [`n${i - 1}`]));
    expect(assignColumns(line).get("n4999")).toBe(4999);
  });
});

describe("layoutCommitGraph", () => {
  it("walks the trunk first-parent from the deepest tip and gives each merged branch a lane", () => {
    const { lanes, nodes } = layoutCommitGraph(HISTORY, { trunkLabel: "main", branchName: (merge) => /^Merge (\S+):/.exec(merge.subject)?.[1] });
    const laneOf = Object.fromEntries(nodes.map((node) => [node.id, node.lane]));
    expect(laneOf.m2).toBe(TRUNK_LANE);
    expect(laneOf.m1).toBe(TRUNK_LANE);
    expect(laneOf.a).toBe(TRUNK_LANE);
    expect(laneOf.b).not.toBe(TRUNK_LANE);
    expect(laneOf.d).toBe(laneOf.e);
    expect(lanes[0]).toEqual({ id: TRUNK_LANE, label: "main", hue: 0 });
    expect(lanes.slice(1).map((lane) => lane.label)).toEqual(["t-1", "t-2"]);
    expect(nodes.map((node) => node.id)).toEqual(HISTORY.map((commit) => commit.id));
    expect(nodes.find((node) => node.id === "m2")).toMatchObject({ merge: true, parents: ["m1", "e"], col: 5 });
  });

  it("shares a row between branches that don't overlap once the ceiling is reached", () => {
    const { lanes } = layoutCommitGraph(HISTORY, { trunkLabel: "main", maxLanes: 2, branchName: (merge) => merge.subject.split(" ")[1].replace(":", "") });
    expect(lanes.map((lane) => lane.label)).toEqual(["main", "t-1, t-2"]);
  });

  it("names a branch from GitHub's and git's merge wording, a decoration, or its sha", () => {
    expect(branchNameFromMerge("Merge pull request #277 from kantorv/feature/CTA-271-x")).toBe("CTA-271-x");
    expect(branchNameFromMerge("Merge branch 'fix/typo' into main")).toBe("typo");
    expect(branchNameFromMerge("Land CFR-1.1: x")).toBeUndefined();
    const decorated = [c("m", ["a", "t"], "Merge"), c("t", ["a"], "t", ["cf/t-1"]), c("a")];
    expect(layoutCommitGraph(decorated, { trunkLabel: "main" }).lanes[1].label).toBe("cf/t-1");
    const bare = [c("m", ["a", "t"], "Merge"), c("t", ["a"]), c("a")];
    expect(layoutCommitGraph(bare, { trunkLabel: "main" }).lanes[1].label).toBe("t");
  });

  it("puts a branch never merged on a lane of its own, and keeps parents outside the graph out", () => {
    const { lanes, nodes } = layoutCommitGraph([c("m2", ["m1"]), c("x", ["a"], "x", ["cf/wip"]), c("m1", ["a"]), c("a", ["outside"])], { trunkLabel: "main" });
    expect(nodes.find((node) => node.id === "m2")!.lane).toBe(TRUNK_LANE);
    expect(lanes.map((lane) => lane.label)).toContain("cf/wip");
    expect(nodes.find((node) => node.id === "a")!.parents).toEqual([]);
  });

  it("draws nothing for no commits", () => {
    expect(layoutCommitGraph([], { trunkLabel: "main" })).toEqual({ lanes: [{ id: TRUNK_LANE, label: "main", hue: 0 }], nodes: [] });
  });
});
