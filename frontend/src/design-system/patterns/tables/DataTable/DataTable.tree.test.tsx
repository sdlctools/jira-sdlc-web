import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "../../../../test/axe";
import type { DataTableColumn } from "./columns";
import DataTable from "./DataTable";

/* A DataTable whose rows are a tree: the depth indent, the chevrons, the test-id overrides. */

type Row = {
  id: string;
  name: string;
  depth: number;
  open?: boolean;
  orders: number;
};

const ROWS: Row[] = [
  { id: "projects", name: "Projects", depth: 0, open: true, orders: 12 },
  { id: "website", name: "Website", depth: 1, open: false, orders: 8 },
  { id: "landing", name: "Landing page", depth: 1, orders: 4 },
  { id: "loose", name: "Loose orders", depth: 0, orders: 3 },
];

const COLUMNS: DataTableColumn<Row, "name" | "orders">[] = [
  { id: "name", header: "Name", render: (row) => row.name },
  { id: "orders", header: "Orders", align: "end", render: (row) => row.orders },
];

const mount = (onToggle = vi.fn(), onRowClick = vi.fn()) => {
  render(
    <DataTable<Row, "name" | "orders">
      columns={COLUMNS}
      rows={ROWS}
      rowId={(row) => row.id}
      sorted
      emptyLabel="Nothing"
      ariaLabel="Folders"
      tree={{
        depth: (row) => row.depth,
        open: (row) => row.open,
        onToggle,
        toggleLabel: (row, open) => `${open ? "Close" : "Open"} ${row.name}`,
      }}
      onRowClick={onRowClick}
      rowLink={(row) => ({ href: `/c/${row.id}` })}
      rowTestId={(row) =>
        row.open === undefined ? `item-${row.id}` : `folder-${row.id}`
      }
      linkTestId={(row) => `link-${row.id}`}
      testId="probe"
    />,
  );
  return { onToggle, onRowClick };
};

describe("DataTable — tree rows", () => {
  it("gives each branch a named chevron saying whether it is open, and each row its own test ids", async () => {
    mount();
    expect(screen.getByTestId("folder-projects-toggle")).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(
      screen.getByRole("button", { name: "Open Website" }),
    ).toHaveAttribute("aria-expanded", "false");
    expect(
      within(screen.getByTestId("item-landing")).queryByRole("button"),
    ).toBeNull();
    expect(screen.getByTestId("link-landing")).toHaveAttribute(
      "href",
      "/c/landing",
    );
    await expectNoAxeViolations(screen.getByTestId("probe"));
  });

  it("toggles a branch from its chevron — from the keyboard too — without the row's click", async () => {
    const user = userEvent.setup();
    const { onToggle, onRowClick } = mount();
    screen.getByRole("button", { name: "Open Website" }).focus();
    await user.keyboard("{Enter}");
    expect(onToggle).toHaveBeenCalledWith(ROWS[1]);
    expect(onRowClick).not.toHaveBeenCalled();
    await user.click(screen.getByTestId("folder-projects"));
    expect(onRowClick).toHaveBeenCalledWith(ROWS[0]);
  });
});

describe("DataTable — the picks' and the link's own ids and name", () => {
  it("puts the caller's test ids on select-all and each pick, and names a row's link by the caller's words", async () => {
    const onChange = vi.fn();
    render(
      <DataTable<Row, "name" | "orders">
        columns={COLUMNS}
        rows={ROWS}
        rowId={(row) => row.id}
        emptyLabel="Nothing"
        ariaLabel="Orders"
        picks={{
          picked: new Set(["loose"]),
          onChange,
          selectAllLabel: "Select all",
          pickLabel: (row) => `Pick ${row.name}`,
          selectAllTestId: "mine-select-all",
          pickTestId: (row) => `mine-row-${row.id}`,
        }}
        hint="Tick a row to pick it"
        rowLink={(row) => ({ href: `/g/${row.id}` })}
        rowLinkLabel={(row) => `${row.name}, ${row.orders} orders`}
        testId="probe"
      />,
    );
    expect(within(screen.getByTestId("mine-row-loose")).getByRole("checkbox")).toBeChecked();
    expect(screen.getByRole("link", { name: "Website, 8 orders" })).toHaveAttribute("href", "/g/website");
    await expectNoAxeViolations(screen.getByTestId("probe"));
    await userEvent.setup().click(within(screen.getByTestId("mine-select-all")).getByRole("checkbox"));
    expect(onChange).toHaveBeenCalledWith(new Set(ROWS.map((row) => row.id)));
  });
});
