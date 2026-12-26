import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "../../../../test/axe";
import FilterChips from "./FilterChips";

const OPTIONS = [{ value: "a", label: "Paid", count: 12 }, { value: "b", label: "Late", count: 0 }, { value: "c", label: "Open" }];

describe("FilterChips", () => {
  it("is a named group of toggles, each named by its words and its count", async () => {
    const { container } = render(<FilterChips value={["b"]} onChange={() => {}} options={OPTIONS} countLabel="invoices" ariaLabel="Filter by state" testId="probe" />);
    expect(screen.getByRole("group", { name: "Filter by state" })).toBe(screen.getByTestId("probe"));
    expect(screen.getByRole("button", { name: "Paid 12 invoices" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("button", { name: "Late 0 invoices" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Open" })).toBe(screen.getByTestId("probe-c"));
    await expectNoAxeViolations(container);
  });

  it("adds a value and takes it off, in the options' order, from the keyboard too", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(<FilterChips value={["b"]} onChange={onChange} options={OPTIONS} ariaLabel="Filter" testId="probe" />);
    await user.click(screen.getByTestId("probe-a"));
    expect(onChange).toHaveBeenLastCalledWith(["a", "b"]);
    await user.tab();
    expect(screen.getByTestId("probe-b")).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(onChange).toHaveBeenLastCalledWith([]);
  });

  it("needs a name", () => {
    // @ts-expect-error - a group of toggles is named
    render(<FilterChips value={[]} onChange={() => {}} options={OPTIONS} testId="probe" />);
  });
});
