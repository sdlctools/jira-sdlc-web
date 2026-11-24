import { describe, expect, it } from "vitest";
import FolderRoundedIcon from "@mui/icons-material/FolderRounded";

import { screensUnder, type NavTreeNode } from "./navTree";
import { sidebarCollapsedFor } from "./sidebarState";

describe("the sidebar's width on a screen", () => {
  it("is the reader's standing choice on an ordinary screen", () => {
    expect(sidebarCollapsedFor(false, false, undefined)).toBe(false);
    expect(sidebarCollapsedFor(false, true, undefined)).toBe(true);
  });

  it("is collapsed on a screen that asks for the room, whatever the choice", () => {
    expect(sidebarCollapsedFor(true, false, undefined)).toBe(true);
    expect(sidebarCollapsedFor(true, true, undefined)).toBe(true);
  });

  it("follows what the reader did with the toggle on such a screen", () => {
    expect(sidebarCollapsedFor(true, false, false)).toBe(false);
    expect(sidebarCollapsedFor(true, true, false)).toBe(false);
    expect(sidebarCollapsedFor(true, false, true)).toBe(true);
  });
});

describe("the screens under a folder", () => {
  const icon = FolderRoundedIcon;
  const screenNode = (to: string): NavTreeNode => ({ kind: "screen", id: to, labelKey: to, icon, to });
  const sub: NavTreeNode = { kind: "folder", id: "sub", labelKey: "sub", icon, children: [screenNode("/a/deep")] };
  const top: NavTreeNode = { kind: "folder", id: "top", labelKey: "top", icon, children: [sub, screenNode("/a")] };

  it("are listed in the tree's order, each with the sub-folders on the way to it", () => {
    expect(screensUnder(top).map(({ screen, trail }) => [screen.to, trail.map((folder) => folder.id)])).toEqual([
      ["/a/deep", ["sub"]],
      ["/a", []],
    ]);
  });

  it("are none for a screen", () => {
    expect(screensUnder(screenNode("/a"))).toEqual([]);
  });
});
