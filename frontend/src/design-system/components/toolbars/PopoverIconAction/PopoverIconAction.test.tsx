import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "../../../../test/axe";
import PopoverIconAction from "./PopoverIconAction";

const Icon = () => <svg aria-hidden />;

describe("PopoverIconAction", () => {
  it("shows its count as a badge, none at 0", () => {
    const { rerender } = render(<PopoverIconAction label="Inbox, 3" icon={<Icon />} count={3} testId="probe">{() => "body"}</PopoverIconAction>);
    expect(screen.getByTestId("probe-badge")).toHaveTextContent("3");
    rerender(<PopoverIconAction label="Inbox" icon={<Icon />} count={0} testId="probe">{() => "body"}</PopoverIconAction>);
    expect(screen.getByTestId("probe-badge").querySelector(".MuiBadge-invisible")).not.toBeNull();
  });

  it("opens its popover, says so, and closes through the body's close", async () => {
    render(<PopoverIconAction label="Inbox, 3" icon={<Icon />} count={3} testId="probe">{(close) => <button onClick={close}>done</button>}</PopoverIconAction>);
    const button = screen.getByRole("button", { name: "Inbox, 3" });
    expect(button).toHaveAttribute("aria-haspopup", "dialog");
    expect(button).toHaveAttribute("aria-expanded", "false");
    await expectNoAxeViolations(screen.getByTestId("probe"));
    await userEvent.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByTestId("probe-popover")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "done" }));
    expect(button).toHaveAttribute("aria-expanded", "false");
  });
});
