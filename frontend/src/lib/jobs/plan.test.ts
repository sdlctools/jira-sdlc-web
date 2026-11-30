import { describe, expect, it } from "vitest";

import type { PlanNode } from "../../api/jobs";
import { applyEdits } from "./plan";

const PLAN: PlanNode[] = [
  { id: "backend", title: "Backend", size: 1200, brief: "Review core/.", role: "reviewer" },
  { id: "frontend", title: "Frontend", size: 800, brief: "Review frontend/.", role: "reviewer" },
  { id: "plugin", title: "Plugin", size: "small", brief: "Review jsw.", role: "reviewer" },
];

describe("applyEdits", () => {
  it("merges, adds, drops and edits in order, as the server does", () => {
    const plan = applyEdits(PLAN, [
      { op: "merge", nodes: ["frontend", "plugin"], title: "Clients" },
      { op: "add", title: "Docs", brief: "Read docs/." },
      { op: "drop", node: "backend" },
      { op: "edit", node: "a1", size: 40 },
    ]);
    expect(plan.map((n) => [n.id, n.title, n.size])).toEqual([["frontend", "Clients", "800 + small"], ["a1", "Docs", 40]]);
    expect(plan[0].merged).toEqual(["frontend", "plugin"]);
    expect(plan[0].brief).toContain("## Plugin\n\nReview jsw.");
    expect(plan[1]).toMatchObject({ role: "reviewer", added: true });
  });

  it("sums numeric sizes, and leaves the proposed plan as it was", () => {
    expect(applyEdits(PLAN, [{ op: "merge", nodes: ["backend", "frontend"] }])[0]).toMatchObject({ title: "Backend + Frontend", size: 2000 });
    expect(PLAN[0].title).toBe("Backend");
  });
});
