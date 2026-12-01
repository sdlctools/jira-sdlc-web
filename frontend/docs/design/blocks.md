# Blocks

`src/blocks/<family>/<Block>/` — the app-aware, presentational tier. A block
knows the app's data shapes (a project, an issue, a conversation) and may use
`src/lib/`'s types and pure helpers, MUI and every design-system tier; it never
imports a screen (`src/views/`), the router (`react-router`) or an API module
(`src/api/`) — only screens read routes and data (`src/blocks/boundary.test.ts`).
Copied from ControlFreak's blocks tier (controlfreak@ada8bed).

Each block is a folder of `Name.tsx`, `Name.test.tsx`, `Name.gallery.tsx`,
`index.ts` and `fixtures.ts` (imported only by its gallery and its test),
re-exported from its family's `index.ts`. Families are registered in
`src/blocks/families.ts`; the gallery's Blocks tier
(`src/views/dev/design/blocksTier.ts`) discovers every block's demos. Blocks
word themselves through `useTranslation()`.

| Block | Family | What it is |
| --- | --- | --- |
| `IssueStatusChip` | status | A Jira issue's status as a `StateBadge`: the board's own words, coloured by `jiraState` (`lib/workspace/jiraStatus.ts`, the one mapping: done, waiting for review, running, cancelled, idle). |
| `IssueTypeIcon` | status | A Jira issue type as Jira marks it in a list (JSW-96): an Epic's bolt, a Story's bookmark, a Task's tick, a Bug, a Sub-task, any other type a page; read from the type's words, coloured from the palette, decorative (the type's words are beside it). |
| `ProjectKeyChip` | status | A project's board key as an outlined chip in the project's series colour (`projectSlots`, the same colour as its line in every chart), named by the project's name. |
| `TrendTile` | charts | A headline figure with its trend: label, the figure (or "not collected", never 0), the last 30 days against the 30 before as a signed chip (green when the rise is good), and the window as a `Sparkline`. |
| `IssuesTable` | tables | Jira issues on `DataTable`: key linking to the issue's view in the app (`issueLink`), its Jira page an icon beside it (without `issueLink`, the key links to Jira), project as its `ProjectKeyChip`, summary, type, `IssueStatusChip`, created, updated; sorted (newest first) and paged in place; the project column optional; every key with its `IssueTypeIcon`. As a `tree` (JSW-96, Jira's List view): each row under its parent's (`parentKey`) when that row is among them, an Epic's and a story's rows opening and closing their children (`DataTableTree`), each level sorted; `tree.open` the rows open until the reader toggles them. |
| `ConversationGrid` | conversations | Several conversations side by side, live (a job's runs, an issue's): a tile per conversation with its name, role, state, figures (tokens, cost, time), its last lines as they come (the newest at the bottom, announced politely while it runs), a note (paused until a reset), its cards answerable in place (a slot the screen fills, its region an id a link on the page can lead to: `cardsId`), a tile that waits on the user marked (`attention`: `AttentionMark`'s edge and pulsing icon, the ask's first line) and a button that opens the full transcript. Presentational: the screen follows the runs and maps them to tiles. |
