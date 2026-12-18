import { describe, expect, it } from "vitest";

import { themes } from "../design-system/themes";
import { appRoutes } from "../routes";
import { navTree, type NavTreeNode } from "../views/main/navTree";
import type { ShellHandle } from "../views/main/routeHandle";
import en from "./en";
import he from "./he";

/** Every leaf key, as dotted paths, so two catalogs can be compared directly. */
const leafKeys = (value: unknown, prefix = ""): string[] =>
  typeof value === "object" && value !== null
    ? Object.entries(value).flatMap(([key, child]) => leafKeys(child, prefix ? `${prefix}.${key}` : key))
    : [prefix];

const read = (catalog: unknown, key: string): unknown =>
  key.split(".").reduce<unknown>((node, part) => (node as Record<string, unknown> | undefined)?.[part], catalog);

/** Every catalog key the sidebar renders, folders and screens alike. */
const navKeys = (nodes: readonly NavTreeNode[]): string[] =>
  nodes.flatMap((node) => [node.labelKey, ...navKeys(node.children ?? [])]);

/** Every route's `handle.title`, at any depth. */
const routeTitleKeys = (routes: typeof appRoutes): string[] =>
  routes.flatMap((route) => {
    const title = (route.handle as ShellHandle | undefined)?.title;
    return [...(title === undefined ? [] : [title]), ...routeTitleKeys(route.children ?? [])];
  });

describe("translation catalogs", () => {
  it("ship the same keys in both languages", () => {
    // `he: typeof en` makes a missing key a compile error; this keeps the
    // failure legible when the suite runs before `tsc`.
    expect(leafKeys(he).sort()).toEqual(leafKeys(en).sort());
  });

  it("leave no string untranslated in Hebrew", () => {
    // Language names are written in each catalog's language, so `language.*` differs anyway.
    // The brand, product names (Git, Jira, GitHub, the .jst/ folder) and the dash for "not measured" read the same in every language.
    // So do a run row's pure formats (JSW-58: "{{context}} / {{window}}", "{{tool}} · {{ago}}", JSW-66: an ask's
    // "{{tool}}: {{text}}", JSW-73: a story feature's "{{kind}}: {{status}}", JSW-101: an environment's operation's
    // "{{action}}: {{status}}") and GitHub's own "PRs", and "QA".
    const identicalOnPurpose = new Set<string>(["app.brandText", "project.tabs.issues", "project.git", "project.jira", "common.notMeasured",
      "register.jst", "setup.sections.github.title", "setup.sections.jira.title",
      "runNumbers.contextOf", "runNumbers.lastTool", "runNumbers.prs", "jobs.asks.permission", "story.lastRun", "story.runKind.qa", "runLimits.kinds.qa", "runLimits.kinds.stack",
      "jobs.environment.opLine", "playgrounds.side.github", "playgrounds.services.pid"]);
    const untranslated = leafKeys(en).filter((key) => !identicalOnPurpose.has(key) && read(en, key) === read(he, key));
    expect(untranslated).toEqual([]);
  });

  it("have no empty string", () => {
    for (const catalog of [en, he]) {
      const empty = leafKeys(catalog).filter((key) => String(read(catalog, key)).trim() === "");
      expect(empty).toEqual([]);
    }
  });

  it.each([
    ["the sidebar's labels", () => navKeys(navTree())],
    ["the routes' titles", () => routeTitleKeys(appRoutes)],
    ["the themes' names", () => themes.map((theme) => theme.labelKey)],
  ])("resolve every key %s use", (_name, keysOf) => {
    const keys = keysOf();
    expect(keys.length).toBeGreaterThan(0);
    for (const catalog of [en, he]) {
      const missing = keys.filter((key) => typeof read(catalog, key) !== "string");
      expect(missing).toEqual([]);
    }
  });
});
