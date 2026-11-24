import type { ReactNode } from "react";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";

/** A few records, the tables' gallery demos' rows — one name in Hebrew, to show `dir="auto"`. */
export const DEMO_ROWS = [
  { id: "r1", name: "Northwind order", owner: "Ada Lovelace", amount: 2700, items: 41, date: "2026-05-12" },
  { id: "r2", name: "הזמנה מתל אביב", owner: "Grace Hopper", amount: undefined, items: 82, date: "2026.11" },
  { id: "r3", name: "Contoso renewal", owner: "Alan Turing", amount: 2650, items: 27, date: undefined },
  { id: "r4", name: "Fabrikam invoice", owner: "Katherine Johnson", amount: 2720, items: 63, date: "2026-03-20" },
] as const;

/**
 * A small plain table for a cell's demo: `head`'s cells over `rows`, each a
 * row of cells — the parts a cell needs around it and nothing more.
 */
export const demoTable = (head: ReactNode, rows: ReactNode[]) => (
  <Table size="small">
    <TableHead>
      <TableRow>{head}</TableRow>
    </TableHead>
    <TableBody>
      {rows.map((row, index) => (
        <TableRow key={index} hover>
          {row}
        </TableRow>
      ))}
    </TableBody>
  </Table>
);

/** {@link demoTable} for a body of whole rows — a demo of a row component (the empty row, the loading row). */
export const demoTableOfRows = (head: ReactNode, rows: ReactNode) => (
  <Table size="small">
    <TableHead>
      <TableRow>{head}</TableRow>
    </TableHead>
    <TableBody>{rows}</TableBody>
  </Table>
);

/** A plain body cell, for the columns around the one a demo shows. */
export const textCell = (text: ReactNode) => <TableCell>{text}</TableCell>;
