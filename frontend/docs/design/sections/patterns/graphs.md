# Graphs patterns — `src/design-system/patterns/graphs/`

Generic graph widgets. Import from `patterns/graphs`. Where a pattern belongs
in the hierarchy: [`README.md`](../../README.md).

Gallery: `/dev/design/patterns/graphs/CommitGraph`, `/dev/design/patterns/graphs/DagGraph`.

## CommitGraph

- **Purpose** — a git history as a lane graph, newest commit at the top:
  rails and curved merge edges in SVG at the rows' start, a dot per commit
  (a ring for a merge), the subject and short sha beside it, a legend naming
  the lanes. Ported from the GitHub Web Viewer's history panel
  (`~/src/lectures/github-101/gh-viewer-backend-app/github-web-viewer`).
- **Layout** — `layoutCommitGraph(commits, options)` (pure, `layout.ts`):
  columns from the parent links (one past the deepest parent, never the
  date), the trunk walked first-parent from the deepest tip, each merge's
  further parents traced back as branches on lanes of their own (a branch
  into a branch too), packed onto at most `maxLanes` rows when they don't
  overlap. A branch is named by `branchName(merge, tip)`, else the merge's
  subject (GitHub's and git's wording), a decoration on its tip, its sha. It
  reads a merge workflow; a squash or rebase history is one lane.
- **Props** — `commits` (`GraphCommit`: `id`, `sha`, `parents`, `refs`,
  `subject`, `author?`, `date?`; newest first), `trunkLabel`, `branchName?`,
  `maxLanes?`, `label` (the list's name), `title?`, `caption?`, `hint`
  (the keys), `lanesLabel`, `emptyLabel`, `rowExtra?` (after the subject),
  `details?` (the selected commit's, under the graph), `selected?` /
  `onSelect?`, `height?` (the most, 560; past it the rows scroll), `testId` (`-row-<sha>`, `-lane-<id>`,
  `-details`, `-empty`, `-hint`).
- **Keys** — each row is a button (`aria-pressed` on the selected, one tab
  stop); ↑ ↓ Home End move the selection and the focus inside the list.
- **Direction** — the graph area is `dir="ltr"` in every language (a picture
  of a history, like a timeline); subjects and lane names read in their own
  direction (`dir="auto"`). Colours are the palette's through `theme.vars`
  set in `style` (a `var()` does not resolve in an SVG attribute): the trunk
  `primary`, branch lanes cycling `secondary`, `success`, `info`, `warning`,
  `error`.
- **Variations** — two features into develop with details; six branches
  over four lanes; Hebrew subjects; empty.

## DagGraph

- **Purpose** — a dependency graph drawn left to right: each node a card (its
  heading, a link to its page; its name; a badge; a short line; an optional
  control such as Start), an arrow from each thing it depends on, solid when
  that dependency is met and dashed while it waits, and optional caps where
  the work starts (`start`) and ends (`end`). Ported from a story's mockup:
  features ordered by "depends on" links, from the story's branch to its final
  QA.
- **Layout** — `layoutDag(ids, edges)` (pure, `layout.ts`): a node's column is
  one past the deepest node it depends on (roots in column 0), its row its
  place in the column in the order given. Nodes on a cycle go one column after
  the rest, so a graph that still holds one draws. `roots` feed from `start`,
  `sinks` into `end`.
- **Props** — `nodes` (`DagNode`: `id`, `heading`, `title`, `tone` (a
  palette key for the bar at its start), `badge?`, `meta?`, `action?`,
  `waiting?` (dashed)), `edges` (`from`, `to`: `to` depends on `from`; `met`),
  `label` (the list's name), `dependsText(ids)` (what a node depends on, read
  with it), `emptyLabel`, `start?` / `end?` (`title`, `caption?`, `waiting?`),
  `testId` (`-node-<id>`, `-edge-<from>-<to>`, `-start`, `-end`, `-empty`).
- **Accessibility** — the cards are HTML over the SVG of the edges, so a
  heading's link and an action are real controls; the cards are a list in the
  given order, each with its dependencies in visually hidden text. The edges
  are a picture (`aria-hidden`).
- **Direction** — the picture keeps left to right in every language, as
  `CommitGraph` does; names read in their own direction (`dir="auto"`). Wider
  than its frame, it scrolls inside it.
