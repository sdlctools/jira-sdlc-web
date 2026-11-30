/**
 * The plan card's edits applied to the proposed plan, as the server applies them (`core.jobs.apply_edits`): the card
 * shows the plan as it will run before the user presses Run, and sends the edits, never the result.
 */
import type { AgentRole, PlanEdit, PlanNode } from "../../api/jobs";

const sizeOf = (nodes: PlanNode[]): PlanNode["size"] => {
  const sizes = nodes.map((n) => n.size);
  if (sizes.every((s) => typeof s === "number")) return (sizes as number[]).reduce((a, b) => a + b, 0);
  const words = sizes.filter((s) => s !== null && s !== "").map(String);
  return words.length > 0 ? words.join(" + ") : null;
};

/** A merge's node: the first's id and role, the titles joined, the briefs one after another under their titles. */
export function merged(nodes: PlanNode[], title = ""): PlanNode {
  return {
    id: nodes[0].id,
    title: title || nodes.map((n) => n.title).join(" + "),
    size: sizeOf(nodes),
    brief: nodes.map((n) => `## ${n.title}\n\n${n.brief}`).join("\n\n"),
    role: nodes[0].role,
    merged: nodes.map((n) => n.id),
  };
}

/** The plan as it will run: `edits` applied in order. An edit that names no node of the plan is skipped. */
export function applyEdits(proposed: readonly PlanNode[], edits: readonly PlanEdit[]): PlanNode[] {
  let plan = proposed.map((n) => ({ ...n }));
  let added = 0;
  for (const edit of edits) {
    const ids = plan.map((n) => n.id);
    if (edit.op === "drop") {
      plan = plan.filter((n) => n.id !== edit.node);
    } else if (edit.op === "merge") {
      if (edit.nodes.length < 2 || edit.nodes.some((id) => !ids.includes(id))) continue;
      const chosen = edit.nodes.map((id) => plan[ids.indexOf(id)]);
      const at = Math.min(...edit.nodes.map((id) => ids.indexOf(id)));
      plan = plan.filter((n) => !edit.nodes.includes(n.id));
      plan.splice(at, 0, merged(chosen, edit.title));
    } else if (edit.op === "add") {
      added += 1;
      let id = `a${added}`;
      while (ids.includes(id)) {
        added += 1;
        id = `a${added}`;
      }
      plan.push({ id, title: edit.title, brief: edit.brief, role: (edit.role ?? "reviewer") as AgentRole, size: edit.size ?? null, added: true });
    } else {
      const at = ids.indexOf(edit.node);
      if (at < 0) continue;
      const { op: _op, node: _node, ...fields } = edit;
      plan[at] = { ...plan[at], ...Object.fromEntries(Object.entries(fields).filter(([, v]) => v !== undefined)) };
    }
  }
  return plan;
}
