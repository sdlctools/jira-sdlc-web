/**
 * **A dependency graph's layout** (`DagGraph`): each node's column is one past the deepest node it depends on (a root
 * is column 0), its row its place in that column, in the order the nodes were given. Nodes on a cycle (which a plan
 * may still hold while someone removes a link) have no depth: they go to one column after the rest, in the given
 * order, so the picture still shows them. Pure, so it is tested on its own.
 */

export type DagEdge = {
  /** What the other depends on. */
  from: string;
  /** What depends on it. */
  to: string;
};

export type DagLayout = {
  /** Each node's `[column, row]`. */
  at: Record<string, readonly [number, number]>;
  columns: number;
  rows: number;
  /** The nodes nothing depends on (the end's inputs) and the ones that depend on nothing (the start's outputs). */
  sinks: string[];
  roots: string[];
  /** Nodes on a cycle. */
  cyclic: string[];
};

export function layoutDag(ids: readonly string[], edges: readonly DagEdge[]): DagLayout {
  const known = new Set(ids);
  const inbound = new Map<string, string[]>(ids.map((id) => [id, []]));
  const outbound = new Map<string, string[]>(ids.map((id) => [id, []]));
  for (const edge of edges) {
    if (!known.has(edge.from) || !known.has(edge.to) || edge.from === edge.to) continue;
    inbound.get(edge.to)?.push(edge.from);
    outbound.get(edge.from)?.push(edge.to);
  }
  // Kahn's order: a node's column once every node it depends on has one.
  const column = new Map<string, number>();
  const waiting = new Map(ids.map((id) => [id, inbound.get(id)?.length ?? 0]));
  const ready = ids.filter((id) => waiting.get(id) === 0);
  while (ready.length > 0) {
    const id = ready.shift() as string;
    column.set(id, Math.max(0, ...(inbound.get(id) ?? []).map((dep) => (column.get(dep) ?? -1) + 1)));
    for (const next of outbound.get(id) ?? []) {
      const left = (waiting.get(next) ?? 0) - 1;
      waiting.set(next, left);
      if (left === 0) ready.push(next);
    }
  }
  const placed = ids.filter((id) => column.has(id));
  const cyclic = ids.filter((id) => !column.has(id));
  const last = placed.length > 0 ? Math.max(...placed.map((id) => column.get(id) as number)) : -1;
  for (const id of cyclic) column.set(id, last + 1);
  const at: Record<string, readonly [number, number]> = {};
  const filled = new Map<number, number>();
  for (const id of ids) {
    const col = column.get(id) as number;
    const row = filled.get(col) ?? 0;
    filled.set(col, row + 1);
    at[id] = [col, row] as const;
  }
  const columns = ids.length === 0 ? 0 : Math.max(...[...column.values()]) + 1;
  return {
    at,
    columns,
    rows: Math.max(0, ...filled.values()),
    sinks: ids.filter((id) => (outbound.get(id) ?? []).length === 0),
    roots: ids.filter((id) => (inbound.get(id) ?? []).length === 0),
    cyclic,
  };
}
