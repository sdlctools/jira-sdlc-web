import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";

import Breadcrumbs from "./Breadcrumbs";

describe("Breadcrumbs", () => {
  it("makes every step above a button and the current place text", () => {
    const openRoot = vi.fn();
    render(
      <Breadcrumbs
        ariaLabel="Folders"
        crumbs={[
          { id: "root", label: "All", onClick: openRoot },
          { id: "f1", label: "Projects", onClick: () => {} },
        ]}
        current="Website"
        testId="probe"
      />,
    );
    const nav = screen.getByRole("navigation", { name: "Folders" });
    expect(within(nav).getAllByRole("button").map((button) => button.textContent)).toEqual(["All", "Projects"]);
    expect(screen.getByTestId("probe-current")).toHaveAttribute("aria-current", "page");
    expect(screen.getByTestId("probe-current")).toHaveTextContent("Website");
    fireEvent.click(screen.getByTestId("probe-root"));
    expect(openRoot).toHaveBeenCalledTimes(1);
  });

  it("takes the current place's own test id", () => {
    render(<Breadcrumbs ariaLabel="Folders" crumbs={[{ id: "root", label: "All", onClick: () => {} }]} current="Website" currentTestId="crumb-f2" testId="probe" />);
    expect(screen.getByTestId("crumb-f2")).toHaveAttribute("aria-current", "page");
  });

  it("separates every step, the last one included", () => {
    render(
      <Breadcrumbs
        ariaLabel="Folders"
        crumbs={[
          { id: "root", label: "All" },
          { id: "f1", label: "Projects" },
        ]}
        current="Website"
        testId="probe"
      />,
    );
    expect(document.querySelectorAll(".MuiBreadcrumbs-separator")).toHaveLength(2);
  });

  it("takes a real link for a step", () => {
    render(<Breadcrumbs ariaLabel="Folders" crumbs={[{ id: "root", label: "All", link: { href: "/x" } }]} current="Here" testId="probe" />);
    expect(screen.getByRole("link", { name: "All" })).toHaveAttribute("href", "/x");
  });

  it("renders the current place as the element asked for — a heading", () => {
    render(<Breadcrumbs ariaLabel="Folders" crumbs={[{ id: "root", label: "All", link: { href: "/x" } }]} current="Here" currentComponent="h1" testId="probe" />);
    const nav = screen.getByRole("navigation", { name: "Folders" });
    const heading = within(nav).getByRole("heading", { level: 1, name: "Here" });
    expect(heading).toHaveAttribute("aria-current", "page");
    expect(heading).toHaveAttribute("data-testid", "probe-current");
  });

  it("is no heading by default", () => {
    render(<Breadcrumbs ariaLabel="Folders" crumbs={[]} current="Here" testId="probe" />);
    expect(screen.queryByRole("heading")).toBeNull();
    expect(screen.getByTestId("probe-current").tagName).toBe("P");
  });
});
