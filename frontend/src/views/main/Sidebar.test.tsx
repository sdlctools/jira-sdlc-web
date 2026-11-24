import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import FolderRoundedIcon from "@mui/icons-material/FolderRounded";
import { Link, MemoryRouter } from "react-router";

import AppThemeWithLang from "../../theme/AppThemeWithLang";
import { expectNoAxeViolations } from "../../test/axe";
import SideBar from "./Sidebar";
import type { NavTreeNode } from "./navTree";

const renderAt = (path: string, tree?: NavTreeNode[], extra?: React.ReactNode) =>
  render(
    <AppThemeWithLang>
      <MemoryRouter initialEntries={[path]}>
        <SideBar tree={tree} />
        {extra}
      </MemoryRouter>
    </AppThemeWithLang>,
  );

const nav = () => screen.getByRole("navigation", { name: "Main navigation" });
const folder = (name: string) => within(nav()).getByRole("button", { name });
const link = (name: string) => within(nav()).queryByRole("link", { name });

describe("the shipped sidebar", () => {
  it("shows the top level: the Workspace folder, About as one row, the Development folder", () => {
    renderAt("/settings");
    expect(folder("Workspace")).toHaveAttribute("aria-expanded", "false");
    expect(link("About")).toHaveAttribute("href", "/about");
    expect(folder("Development")).toHaveAttribute("aria-expanded", "false");
    expect(link("Issues")).toBeNull();
  });

  it("opens the chain to the route's screen and marks it the current page", () => {
    renderAt("/projects");
    expect(folder("Workspace")).toHaveAttribute("aria-expanded", "true");
    expect(link("Projects")).toHaveAttribute("aria-current", "page");
    expect(link("Issues")).not.toHaveAttribute("aria-current");
    expect(folder("Development")).toHaveAttribute("aria-expanded", "false");
  });

  it("marks a top-level row current by an exact match only", () => {
    renderAt("/about");
    expect(link("About")).toHaveAttribute("aria-current", "page");
  });

  it("opens one folder at a time, and a second click shuts it", async () => {
    const user = userEvent.setup();
    renderAt("/settings");
    await user.click(folder("Workspace"));
    expect(folder("Workspace")).toHaveAttribute("aria-expanded", "true");
    await user.click(folder("Development"));
    expect(folder("Development")).toHaveAttribute("aria-expanded", "true");
    expect(folder("Workspace")).toHaveAttribute("aria-expanded", "false");
    await user.click(folder("Development"));
    expect(folder("Development")).toHaveAttribute("aria-expanded", "false");
  });

  it("follows a navigation to a screen under another folder", async () => {
    const user = userEvent.setup();
    renderAt("/issues", undefined, <Link to="/dev/design">go to the gallery</Link>);
    expect(folder("Workspace")).toHaveAttribute("aria-expanded", "true");
    await user.click(screen.getByRole("link", { name: "go to the gallery" }));
    expect(folder("Development")).toHaveAttribute("aria-expanded", "true");
    expect(folder("Workspace")).toHaveAttribute("aria-expanded", "false");
  });

  it("has no WCAG A / AA violations, folders open", async () => {
    renderAt("/projects");
    await expectNoAxeViolations(nav());
  });
});

describe("a deeper tree", () => {
  const icon = FolderRoundedIcon;
  const tree: NavTreeNode[] = [
    {
      kind: "folder",
      id: "top",
      labelKey: "nav.folders.workspace",
      icon,
      children: [
        {
          kind: "folder",
          id: "inner",
          labelKey: "nav.folders.about",
          icon,
          children: [{ kind: "screen", id: "/deep", labelKey: "nav.projects", icon, to: "/deep" }],
        },
      ],
    },
  ];

  it("opens every folder above a nested screen, and nests each level's rows as a list in its item", () => {
    renderAt("/deep", tree);
    expect(folder("Workspace")).toHaveAttribute("aria-expanded", "true");
    expect(folder("About")).toHaveAttribute("aria-expanded", "true");
    const row = link("Projects")!;
    expect(row).toHaveAttribute("aria-current", "page");
    // ul > li > ul > li > ul > li > a
    expect(row.closest("li")?.parentElement?.closest("li")?.parentElement?.closest("li")).not.toBeNull();
  });

  it("closes a folder's descendants with it", async () => {
    const user = userEvent.setup();
    renderAt("/deep", tree);
    await user.click(folder("Workspace"));
    expect(folder("Workspace")).toHaveAttribute("aria-expanded", "false");
    await user.click(folder("Workspace"));
    expect(folder("About")).toHaveAttribute("aria-expanded", "false");
  });
});
