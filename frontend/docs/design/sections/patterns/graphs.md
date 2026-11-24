# Graphs patterns — `src/design-system/patterns/graphs/`

Generic graph widgets. Import from `patterns/graphs`. Where a pattern belongs
in the hierarchy: [`README.md`](../../README.md).

Gallery: `/dev/design/patterns/graphs/CommitGraph`.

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
