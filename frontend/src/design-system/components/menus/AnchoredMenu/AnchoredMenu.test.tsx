import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

import AnchoredMenu from "./AnchoredMenu";

describe("AnchoredMenu", () => {
  it("hangs from its anchor with link and action entries, the current one marked", () => {
    const anchor = document.createElement("button");
    document.body.appendChild(anchor);
    const onClose = vi.fn();
    const drill = vi.fn();
    render(
      <AnchoredMenu
        anchorEl={anchor}
        onClose={onClose}
        entries={[
          { id: "player", label: "Player", link: { href: "/rep/1" }, selected: true },
          { id: "drill", label: "Drill", onClick: drill },
        ]}
        testId="probe"
      />,
    );
    expect(screen.getByTestId("probe-player")).toHaveAttribute("href", "/rep/1");
    expect(screen.getByTestId("probe-player")).toHaveAttribute("aria-current", "page");
    fireEvent.click(screen.getByTestId("probe-drill"));
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(drill).toHaveBeenCalledTimes(1);
    anchor.remove();
  });

  it("leaves the menu open when a check is chosen, and says whether it is on", () => {
    const anchor = document.createElement("button");
    document.body.appendChild(anchor);
    const onClose = vi.fn();
    const toggle = vi.fn();
    render(
      <AnchoredMenu
        anchorEl={anchor}
        onClose={onClose}
        entries={[{ id: "a", label: "Paid", checked: true, onClick: toggle }, { id: "b", label: "Late", checked: false }, { id: "c", label: "More" }]}
        testId="probe"
      />,
    );
    expect(screen.getByRole("menuitemcheckbox", { name: "Paid" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("menuitemcheckbox", { name: "Late" })).toHaveAttribute("aria-checked", "false");
    fireEvent.click(screen.getByTestId("probe-a"));
    expect(toggle).toHaveBeenCalledTimes(1);
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("menuitem", { name: "More" }));
    expect(onClose).toHaveBeenCalledTimes(1);
    anchor.remove();
  });

  it("is closed without an anchor", () => {
    render(<AnchoredMenu anchorEl={null} onClose={() => {}} entries={[{ id: "a", label: "A" }]} testId="probe" />);
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("names its entries under another prefix when asked", () => {
    const anchor = document.createElement("button");
    document.body.appendChild(anchor);
    render(<AnchoredMenu anchorEl={anchor} onClose={() => {}} entries={[{ id: "end", label: "End", link: { href: "/g/end" } }]} entryTestIdPrefix="orders-r" testId="orders-r-menu" />);
    expect(screen.getByTestId("orders-r-end")).toHaveAttribute("href", "/g/end");
    expect(screen.getByTestId("orders-r-menu")).toBeInTheDocument();
    anchor.remove();
  });
});
