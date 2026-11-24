import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";

import AppThemeWithLang from "../../theme/AppThemeWithLang";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";
import { stubNarrowViewport } from "../../test/viewport";
import SideBar from "./Sidebar";
import { SIDEBAR_STORAGE_KEY } from "./sidebarState";

const container = () => screen.getByTestId("layout-sidebar-container");
const isCollapsed = () => container().hasAttribute("data-collapsed");
const nav = () => screen.getByRole("navigation", { name: "Main navigation" });

describe("the collapsed sidebar", () => {
  const renderRail = (path: string) =>
    render(
      <AppThemeWithLang>
        <MemoryRouter initialEntries={[path]}>
          <SideBar collapsed />
        </MemoryRouter>
      </AppThemeWithLang>,
    );

  it("is a rail of the top level's icons, each named", async () => {
    renderRail("/");
    expect(within(nav()).getByRole("link", { name: "About" })).toHaveAttribute("href", "/about");
    expect(within(nav()).getByRole("button", { name: "Workspace" })).toHaveAttribute("aria-haspopup", "menu");
    // No words on the rail: the names are the controls' accessible names.
    expect(nav()).toHaveTextContent("");
    // Rendered on its own (the drawer's way), the sidebar has no collapse control.
    expect(screen.queryByTestId("layout-nav-toggle")).toBeNull();
    await expectNoAxeViolations(nav());
  });

  it("marks the current screen, and the folder holding it", () => {
    renderRail("/about");
    expect(within(nav()).getByRole("link", { name: "About" })).toHaveAttribute("aria-current", "page");
    expect(within(nav()).getByRole("button", { name: "Workspace" })).not.toHaveClass("Mui-selected");
  });

  it("opens a folder as a menu of its screens", async () => {
    renderRail("/projects");
    const folder = within(nav()).getByRole("button", { name: "Workspace" });
    expect(folder).toHaveClass("Mui-selected");
    await userEvent.click(folder);
    const menu = screen.getByTestId("layout-sidebar-rail-menu-workspace");
    expect(within(menu).getByRole("menuitem", { name: "Issues" })).toHaveAttribute("href", "/issues");
    expect(within(menu).getByRole("menuitem", { name: "Projects" })).toHaveAttribute("aria-current", "page");
  });
});

describe("collapsing the sidebar", () => {
  it("is the sidebar's last row: a rail, and back", async () => {
    renderApp("/issues");
    expect(isCollapsed()).toBe(false);
    const toggle = screen.getByRole("button", { name: "Collapse navigation" });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(toggle);
    expect(isCollapsed()).toBe(true);
    expect(within(nav()).queryByRole("link", { name: "Issues" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Expand navigation" }));
    expect(isCollapsed()).toBe(false);
    expect(within(nav()).getByRole("link", { name: "Issues" })).toBeInTheDocument();
  });

  it("is remembered for the next visit", async () => {
    const first = renderApp("/issues");
    await userEvent.click(screen.getByRole("button", { name: "Collapse navigation" }));
    expect(localStorage.getItem(SIDEBAR_STORAGE_KEY)).toBe("collapsed");
    first.unmount();
    renderApp("/about");
    expect(isCollapsed()).toBe(true);
  });

  it("navigates from the rail's folder menu and stays collapsed", async () => {
    localStorage.setItem(SIDEBAR_STORAGE_KEY, "collapsed");
    const { router } = renderApp("/about");
    await userEvent.click(within(nav()).getByRole("button", { name: "Workspace" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Issues" }));
    expect(router.state.location.pathname).toBe("/issues");
    expect(isCollapsed()).toBe(true);
  });

  it("has no toggle under the breakpoint, where the sidebar is a drawer, whole", async () => {
    localStorage.setItem(SIDEBAR_STORAGE_KEY, "collapsed");
    stubNarrowViewport();
    renderApp("/issues");
    expect(screen.queryByTestId("layout-nav-toggle")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Open navigation" }));
    expect(within(screen.getByTestId("layout-nav-drawer")).getByRole("link", { name: "Issues" })).toBeInTheDocument();
  });
});

const findExpand = () => screen.findByRole("button", { name: "Expand navigation" });

describe("settings", () => {
  it("is an icon in the header, not a sidebar entry", async () => {
    const { router } = renderApp("/issues");
    expect(within(nav()).queryByText("Settings")).toBeNull();
    await userEvent.click(within(screen.getByRole("banner")).getByRole("link", { name: "Settings" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Settings" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/settings/appearance");
  });
});

describe("a screen that asks for the collapsed sidebar", () => {
  it("opens with the rail, whatever the reader's choice, and does not change that choice", async () => {
    const { router } = renderApp("/dev/design");
    expect(await findExpand()).toBeInTheDocument();
    expect(isCollapsed()).toBe(true);
    expect(localStorage.getItem(SIDEBAR_STORAGE_KEY)).toBeNull();
    // Leaving it gives the sidebar back as the reader likes it.
    await router.navigate("/issues");
    expect(await screen.findByRole("button", { name: "Collapse navigation" })).toBeInTheDocument();
    expect(isCollapsed()).toBe(false);
  });

  it("can be widened there, until the reader leaves it", async () => {
    const { router } = renderApp("/issues");
    await router.navigate("/dev/design");
    await userEvent.click(await findExpand());
    expect(isCollapsed()).toBe(false);
    expect(localStorage.getItem(SIDEBAR_STORAGE_KEY)).toBeNull();
    await router.navigate("/issues");
    expect(await screen.findByRole("heading", { level: 1, name: "Issues" })).toBeInTheDocument();
    await router.navigate("/dev/design");
    expect(await findExpand()).toBeInTheDocument();
    expect(isCollapsed()).toBe(true);
  });
});
