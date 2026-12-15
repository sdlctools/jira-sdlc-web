/**
 * **The blocks' families**, in the order the gallery's Blocks tier shows them.
 * A block is a complex, **domain-aware**, presentational component — it knows
 * the app's data shapes (a project, an issue, a conversation) but never where
 * they come from (`docs/design/blocks.md`).
 *
 * A family is a folder under `src/blocks/` holding its blocks, each a folder
 * of its own, and an `index.ts` that is the family's whole public surface. The
 * titles are the dev-only gallery's, so they are plain English.
 */
export const BLOCK_FAMILIES = [
  { id: "status", title: "Status" },
  { id: "charts", title: "Charts" },
  { id: "tables", title: "Tables" },
  { id: "conversations", title: "Conversations" },
] as const;

export type BlockFamilyId = (typeof BLOCK_FAMILIES)[number]["id"];
