import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Link as RouterLink } from "react-router";

import { expectNoAxeViolations } from "../../../../test/axe";
import StatTile from "./StatTile";

describe("StatTile", () => {
  it("shows the label, the figure and its detail, and is no control without an action", async () => {
    render(<StatTile label="Turns" value="9" detail={<span>9 succeeded</span>} testId="probe" />);
    expect(screen.getByTestId("probe")).toHaveTextContent("Turns");
    expect(screen.getByTestId("probe-value")).toHaveTextContent("9");
    expect(screen.getByTestId("probe-value").querySelector("[dir='ltr']")).not.toBeNull();
    expect(screen.getByTestId("probe-detail")).toHaveTextContent("9 succeeded");
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByRole("link")).toBeNull();
    await expectNoAxeViolations(screen.getByTestId("probe"));
  });

  it("leaves the detail out when not given", () => {
    render(<StatTile label="Attempts" value="5" testId="probe" />);
    expect(screen.queryByTestId("probe-detail")).toBeNull();
  });

  it("is one button named by its contents, from the keyboard too", async () => {
    const user = userEvent.setup();
    const onOpen = vi.fn();
    render(<StatTile label="Turns" value="9" onOpen={onOpen} testId="probe" />);
    const button = screen.getByRole("button", { name: /Turns.*9/ });
    await user.click(button);
    button.focus();
    await user.keyboard("{Enter}");
    expect(onOpen).toHaveBeenCalledTimes(2);
    await expectNoAxeViolations(screen.getByTestId("probe"));
  });

  it("is a link when given one", () => {
    render(
      <MemoryRouter>
        <StatTile label="Plans" value="1" link={{ component: RouterLink, to: "/plans" }} testId="probe" />
      </MemoryRouter>,
    );
    expect(screen.getByRole("link", { name: /Plans/ })).toHaveAttribute("href", "/plans");
    expect(screen.getByTestId("probe-open")).toBeInTheDocument();
  });

  it("requires a label", () => {
    // @ts-expect-error: a tile is named by its label
    render(<StatTile value="1" testId="probe" />);
    expect(screen.getByTestId("probe")).toBeInTheDocument();
  });
});
