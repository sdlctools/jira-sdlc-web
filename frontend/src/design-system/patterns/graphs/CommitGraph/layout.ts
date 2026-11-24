/**
 * **Where a commit graph draws each commit** — pure: commits in, lanes and
 * columns out; no clock, no theme. Ported from the GitHub Web Viewer
 * (`src/data/githubHistoryView.ts`, `src/components/graphLayout.ts` of
 * `~/src/lectures/github-101/gh-viewer-backend-app/github-web-viewer`).
 *
 * Git records neither which row a commit is drawn on nor which column, so
 * both are inferred from the parent links: the trunk is the first-parent walk
 * back from the deepest tip, every further parent of a merge on it is the tip
 * of a branch (traced back the same way, recursively, so a branch merged into
 * a branch gets its own row), and branches that do not overlap share a row.
 * It reads a merge workflow; a squash or rebase history is one straight lane.
 */

/** One commit, as `git log` gives it. */
export type GraphCommit = {
  /** Full hash: what `parents` are written in. */
  id: string;
  /** Abbreviated hash, shown in the row. */
  sha: string;
  /** Full hashes of the parents, the first parent first. */
  parents: readonly string[];
  /** Decorations (`%D`): branch tips and tags at this commit. */
  refs: readonly string[];
  /** The first line of the message. */
  subject: string;
  author?: string;
  /** ISO 8601. */
  date?: string;
};

/** One row of rails. `hue` indexes the lane colours; the trunk is 0. */
export type GraphLane = { id: string; label: string; hue: number };

/** One commit placed: its lane and its column (one past its deepest parent). */
export type GraphNode = {
  id: string;
  sha: string;
  lane: string;
  col: number;
  /** The parents that are in the graph. */
  parents: string[];
  merge: boolean;
};

export type GraphLayout = { lanes: GraphLane[]; nodes: GraphNode[] };

export type CommitGraphLayoutOptions = {
  /** The trunk lane's label (the branch everything was merged into). */
  trunkLabel: string;
  /** Rows to spread the branches over, the trunk included: a soft ceiling. Default 6. */
  maxLanes?: number;
  /**
   * The name of the branch `merge` merged in, whose newest commit is `tip`.
   * Absent or `undefined`, the merge's subject is read ("Merge pull request
   * #N from …", "Merge branch '…'"), then a decoration on the tip, then the
   * tip's short sha.
   */
  branchName?: (merge: GraphCommit, tip: GraphCommit) => string | undefined;
};

export const TRUNK_LANE = "trunk";
/** How many colours the branch lanes cycle through after the trunk's. */
export const LANE_HUES = 5;
const DEFAULT_MAX_LANES = 6;
const BRANCH_PREFIXES = /^(feature|feat|hotfix|bugfix|fix|release|chore)\//;

/**
 * Each commit's column: one past its deepest parent, 0 for a root. Not the
 * date (a skewed clock would draw a child before its parent). A parent not in
 * the input is ignored. Iterative, so a long linear history can't overflow
 * the stack.
 */
export function assignColumns(commits: readonly GraphCommit[]): Map<string, number> {
  const byId = new Map(commits.map((commit) => [commit.id, commit]));
  const cols = new Map<string, number>();
  for (const start of commits) {
    if (cols.has(start.id)) continue;
    const stack: { id: string; expanded: boolean }[] = [{ id: start.id, expanded: false }];
    while (stack.length > 0) {
      const frame = stack.pop()!;
      if (cols.has(frame.id)) continue;
      const commit = byId.get(frame.id)!;
      const known = commit.parents.filter((parent) => byId.has(parent));
      if (!frame.expanded && known.some((parent) => !cols.has(parent))) {
        stack.push({ id: frame.id, expanded: true });
        for (const parent of known) if (!cols.has(parent)) stack.push({ id: parent, expanded: false });
        continue;
      }
      cols.set(commit.id, known.length > 0 ? Math.max(...known.map((parent) => cols.get(parent)!)) + 1 : 0);
    }
  }
  return cols;
}

/** The branch a merge merged in, read off its subject: GitHub's and git's own wording. */
export function branchNameFromMerge(subject: string): string | undefined {
  const pull = /^Merge pull request #\d+ from [^\s/]+\/(\S+)/.exec(subject);
  if (pull) return pull[1].replace(BRANCH_PREFIXES, "");
  const quoted = /^Merge (?:remote-tracking )?branch '(?:[^'/]+\/)?([^']+)'/.exec(subject);
  if (quoted) return quoted[1].replace(BRANCH_PREFIXES, "");
  return undefined;
}

function branchNameFromRefs(commit: GraphCommit): string | undefined {
  for (const ref of commit.refs) {
    const name = ref.split(" -> ").pop()!.replace(/^origin\//, "");
    if (name === "HEAD" || name.startsWith("tag:")) continue;
    return name.replace(BRANCH_PREFIXES, "");
  }
  return undefined;
}

/** First-parent from `from` until a commit already placed (the merge base); oldest first. */
function firstParentRun(from: string, byId: Map<string, GraphCommit>, claimed: Set<string>): string[] {
  const run: string[] = [];
  for (let id: string | undefined = from; id !== undefined && byId.has(id) && !claimed.has(id); ) {
    run.push(id);
    claimed.add(id);
    id = byId.get(id)!.parents[0];
  }
  return run.reverse();
}

type Segment = { name: string; ids: string[]; minCol: number; maxCol: number };

/** The lanes and each commit's lane. */
export function inferLanes(
  commits: readonly GraphCommit[],
  cols: Map<string, number>,
  options: CommitGraphLayoutOptions,
): { lanes: GraphLane[]; laneOf: Map<string, string> } {
  const byId = new Map(commits.map((commit) => [commit.id, commit]));
  const claimed = new Set<string>();
  const laneOf = new Map<string, string>();

  const parentIds = new Set(commits.flatMap((commit) => commit.parents));
  const tip = commits
    .filter((commit) => !parentIds.has(commit.id))
    .reduce<GraphCommit | undefined>((deepest, candidate) => (deepest === undefined || cols.get(candidate.id)! > cols.get(deepest.id)! ? candidate : deepest), undefined);
  const trunkIds = tip !== undefined ? firstParentRun(tip.id, byId, claimed) : [];
  for (const id of trunkIds) laneOf.set(id, TRUNK_LANE);

  const segments: Segment[] = [];
  const queue = [...trunkIds];
  const span = (ids: string[]) => ({ minCol: Math.min(...ids.map((id) => cols.get(id)!)), maxCol: Math.max(...ids.map((id) => cols.get(id)!)) });
  while (queue.length > 0) {
    const merge = byId.get(queue.shift()!)!;
    for (const parent of merge.parents.slice(1)) {
      const ids = firstParentRun(parent, byId, claimed);
      if (ids.length === 0) continue;
      const branchTip = byId.get(ids[ids.length - 1])!;
      const name = options.branchName?.(merge, branchTip) ?? branchNameFromMerge(merge.subject) ?? branchNameFromRefs(branchTip) ?? branchTip.sha;
      segments.push({ name, ids, ...span(ids) });
      queue.push(...ids);
    }
  }
  // Never merged: no merge names it; its own decoration may.
  for (const commit of commits) {
    if (claimed.has(commit.id)) continue;
    const ids = firstParentRun(commit.id, byId, claimed);
    segments.push({ name: branchNameFromRefs(commit) ?? commit.sha, ids, ...span(ids) });
  }

  /*
    Packing, oldest branch first: a branch goes back on its own rail when it
    merged twice; otherwise a new row while there is room, then the row free
    the longest. A row takes a branch only after everything on it has finished
    (with a column's gap, so the diagonals don't cross).
  */
  const rows: Segment[][] = [];
  const roomForMore = () => rows.length < Math.max(1, (options.maxLanes ?? DEFAULT_MAX_LANES) - 1);
  const endOf = (row: Segment[]) => row[row.length - 1].maxCol;
  for (const segment of [...segments].sort((a, b) => a.minCol - b.minCol)) {
    const sameBranch = rows.find((row) => row.some((placed) => placed.name === segment.name) && segment.minCol > endOf(row));
    const fits = rows.filter((row) => segment.minCol > endOf(row) + 1);
    if (sameBranch !== undefined) sameBranch.push(segment);
    else if (fits.length === 0 || roomForMore()) rows.push([segment]);
    else fits.reduce((freest, row) => (endOf(row) < endOf(freest) ? row : freest)).push(segment);
  }

  const lanes: GraphLane[] = [{ id: TRUNK_LANE, label: options.trunkLabel, hue: 0 }];
  rows.forEach((row, index) => {
    const id = `branch-${index + 1}`;
    lanes.push({ id, label: [...new Set(row.map((segment) => segment.name))].join(", "), hue: (index % LANE_HUES) + 1 });
    for (const segment of row) for (const commitId of segment.ids) laneOf.set(commitId, id);
  });
  return { lanes, laneOf };
}

/** The whole layout: the lanes, and every commit placed, in the order given. */
export function layoutCommitGraph(commits: readonly GraphCommit[], options: CommitGraphLayoutOptions): GraphLayout {
  const cols = assignColumns(commits);
  const { lanes, laneOf } = inferLanes(commits, cols, options);
  const present = new Set(commits.map((commit) => commit.id));
  return {
    lanes,
    nodes: commits.map((commit) => ({
      id: commit.id,
      sha: commit.sha,
      lane: laneOf.get(commit.id) ?? TRUNK_LANE,
      col: cols.get(commit.id) ?? 0,
      parents: commit.parents.filter((parent) => present.has(parent)),
      merge: commit.parents.length > 1,
    })),
  };
}
