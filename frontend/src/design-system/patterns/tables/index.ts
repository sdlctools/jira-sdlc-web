/**
 * **The Tables patterns' public surface** — a screen imports this section's
 * patterns from here and nowhere deeper: `DataTable`. The reference is
 * `docs/design/sections/patterns/tables.md`.
 */
export * from "./DataTable";
// Every table pattern's optional paging: one shape, `DataTable`'s.
export type { TablePaging } from "./paging";
