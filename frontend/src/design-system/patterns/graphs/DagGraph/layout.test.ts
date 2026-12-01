import { describe, expect, it } from "vitest";

import { layoutDag } from "./layout";

describe("layoutDag", () => {
  it("puts each node one column past the deepest it depends on, keeping the given order in a column", () => {
    const layout = layoutDag(["a", "b", "c", "d"], [{ from: "a", to: "b" }, { from: "a", to: "c" }, { from: "b", to: "d" }, { from: "c", to: "d" }]);
    expect(layout.at).toEqual({ a: [0, 0], b: [1, 0], c: [1, 1], d: [2, 0] });
    expect(layout.columns).toBe(3);
    expect(layout.rows).toBe(2);
    expect(layout.roots).toEqual(["a"]);
    expect(layout.sinks).toEqual(["d"]);
    expect(layout.cyclic).toEqual([]);
  });

  it("goes by the deepest dependency, not the first", () => {
    const layout = layoutDag(["a", "b", "c"], [{ from: "a", to: "c" }, { from: "a", to: "b" }, { from: "b", to: "c" }]);
    expect(layout.at.c).toEqual([2, 0]);
  });

  it("places the nodes of a cycle after the rest, and ignores edges to unknown nodes and onto themselves", () => {
    const layout = layoutDag(["a", "x", "y"], [{ from: "x", to: "y" }, { from: "y", to: "x" }, { from: "a", to: "zz" }, { from: "a", to: "a" }]);
    expect(layout.cyclic).toEqual(["x", "y"]);
    expect(layout.at).toEqual({ a: [0, 0], x: [1, 0], y: [1, 1] });
  });

  it("lays out nothing for no nodes", () => {
    expect(layoutDag([], [])).toEqual({ at: {}, columns: 0, rows: 0, sinks: [], roots: [], cyclic: [] });
  });
});
