import { describe, expect, it } from "vitest";
import { matchRoutes, type RouteObject } from "react-router";

import { appRoutes } from "./routes";
import { navItems } from "./views/main/navItems";
import { titleKeyOf } from "./views/main/routeHandle";

/** Every route, flattened with its path. */
const flatten = (routes: readonly RouteObject[]): RouteObject[] =>
  routes.flatMap((route) => [route, ...flatten(route.children ?? [])]);

describe("the route table", () => {
  it("names every screen route in its handle", () => {
    const screens = flatten(appRoutes).filter((route) => route.element !== undefined && route !== appRoutes[0]);
    for (const route of screens) {
      expect((route.handle as { title?: string } | undefined)?.title, route.path ?? "index").toMatch(/^pages\./);
    }
  });

  it("answers every sidebar entry with its own route, not the not-found one", () => {
    for (const { to } of navItems()) {
      const matches = matchRoutes(appRoutes, to) ?? [];
      const leaf = matches[matches.length - 1];
      expect(leaf?.route.path, to).not.toBe("*");
      expect(titleKeyOf(matches.map((match) => ({ ...match, handle: match.route.handle }) as never)), to).toBeDefined();
    }
  });

  it("ends on the not-found catch-all", () => {
    const children = appRoutes[0].children ?? [];
    expect(children[children.length - 1].path).toBe("*");
  });

  it("routes a project's tab to the tab route", () => {
    const matches = matchRoutes(appRoutes, "/projects/demo/commits") ?? [];
    expect(matches[matches.length - 1].route.path).toBe("/projects/:slug/:tab");
  });
});
