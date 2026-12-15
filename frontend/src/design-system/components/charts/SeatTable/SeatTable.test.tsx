import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "../../../../test/axe";
import SeatTable, { type SeatTableSeat } from "./SeatTable";

const SEATS: SeatTableSeat[] = [
  { id: "executor", role: "Executor", occupant: { name: "opus-high", mark: "Op", slot: 0 }, emptyLabel: "built-in", label: "Executor: opus-high" },
  { id: "qa", role: "QA", occupant: null, emptyLabel: "built-in", label: "QA: built-in", hint: "Checks it in a browser" },
];

describe("SeatTable", () => {
  it("draws the table's title and badge, a filled seat with its name and role, an empty one dashed", async () => {
    render(<SeatTable title="acme" label="Team acme" badge="Default" seats={SEATS} testId="t" />);
    const group = screen.getByRole("group", { name: "Team acme" });
    expect(screen.getByTestId("t-title")).toHaveTextContent("acme");
    expect(screen.getByTestId("t-badge")).toHaveTextContent("Default");
    expect(within(group).getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByTestId("t-seat-executor-name")).toHaveTextContent("opus-high");
    expect(screen.getByTestId("t-seat-executor-role")).toHaveTextContent("Executor");
    expect(screen.getByTestId("t-seat-executor-avatar")).toHaveAttribute("data-filled", "true");
    expect(screen.getByTestId("t-seat-executor-avatar")).toHaveTextContent("Op");
    expect(screen.getByTestId("t-seat-qa-avatar")).toHaveAttribute("data-filled", "false");
    expect(screen.getByTestId("t-seat-qa-empty")).toHaveTextContent("built-in");
    expect(screen.queryByRole("button")).toBeNull(); // no onSeatSelect: read only
    await expectNoAxeViolations(group);
  });

  it("makes each seat a named button that reports itself as the anchor, by click and by keyboard", async () => {
    const onSeatSelect = vi.fn();
    const { rerender } = render(<SeatTable title="acme" label="Team acme" seats={SEATS} onSeatSelect={onSeatSelect} expandedSeat="qa" testId="t" />);
    const user = userEvent.setup();
    const executor = screen.getByRole("button", { name: "Executor: opus-high" });
    expect(executor).toHaveAttribute("aria-haspopup", "menu");
    expect(executor).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByRole("button", { name: "QA: built-in" })).toHaveAttribute("aria-expanded", "true");
    await user.click(executor);
    expect(onSeatSelect).toHaveBeenLastCalledWith("executor", executor);
    await user.tab(); // from the seat just clicked to the next
    expect(screen.getByRole("button", { name: "QA: built-in" })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(onSeatSelect).toHaveBeenLastCalledWith("qa", screen.getByRole("button", { name: "QA: built-in" }));
    await expectNoAxeViolations(screen.getByRole("group", { name: "Team acme" }));
    rerender(<SeatTable title="acme" label="Team acme" seats={SEATS} onSeatSelect={onSeatSelect} disabled testId="t" />);
    expect(screen.getByRole("button", { name: "Executor: opus-high" })).toBeDisabled();
  });

  it("lays out any number of seats", () => {
    const many = Array.from({ length: 7 }, (_, i) => ({ ...SEATS[1], id: `s${i}`, label: `Seat ${i}` }));
    render(<SeatTable title="big" label="Big" seats={many} testId="t" />);
    expect(screen.getAllByRole("listitem")).toHaveLength(7);
  });

  it("requires its accessible name", () => {
    // @ts-expect-error label is required: the figure is always named
    render(<SeatTable title="x" seats={[]} testId="t" />);
  });
});
