import { describe, expect, it } from "vitest";

/*
  The blocks' boundary (contract §0.2): a block is presentational, so
  nothing under `src/blocks/` that isn't a test imports a screen
  (`src/views/`), the router (`react-router`) or an API module
  (`src/api/`). Only screens read routes and data. Text-based, as this
  app has no ESLint boundary rule: every block source is read as text,
  its import specifiers are resolved against the importing file, and
  the resolved paths are checked — an `api` segment elsewhere (a
  helper named `apiary`, a design-system path) is not the API module.
*/

const sources = import.meta.glob<string>("./**/*.{ts,tsx}", { query: "?raw", import: "default", eager: true });

const isTestFile = (path: string) => /\.test\.tsx?$/.test(path);

/** Every import / re-export / dynamic-import specifier named in a source text. */
export const importSpecifiersOf = (code: string): string[] =>
  [...code.matchAll(/(?:from\s+|import\s*\(\s*|import\s+)["']([^"']+)["']/g)].map((match) => match[1]);

/**
 * A specifier resolved to a workspace path: `@/…` is the `src/` alias;
 * a relative specifier is resolved against the importing file (a glob
 * key under `src/blocks/`, or `fromPath` when a probe names one).
 */
export const resolveSpecifier = (specifier: string, fromPath = "./tables/Probe/Probe.tsx"): string => {
  if (specifier.startsWith("@/")) return `src/${specifier.slice(2)}`;
  if (!specifier.startsWith(".")) return specifier;
  const dir = ["src", "blocks", ...fromPath.replace(/^\.\//, "").split("/").slice(0, -1)];
  for (const part of specifier.split("/")) {
    if (part === "..") dir.pop();
    else if (part !== "." && part !== "") dir.push(part);
  }
  return dir.join("/");
};

/** Whether one specifier, from `fromPath`, crosses the blocks' boundary. */
export const isForbiddenImport = (specifier: string, fromPath?: string): boolean => {
  if (specifier === "react-router" || specifier.startsWith("react-router/")) return true;
  const resolved = resolveSpecifier(specifier, fromPath);
  return (
    resolved === "src/views" ||
    resolved.startsWith("src/views/") ||
    resolved === "src/api" ||
    resolved.startsWith("src/api/")
  );
};

/** The forbidden specifiers in one source text, resolved from `fromPath`. */
export const forbiddenImportsOf = (code: string, fromPath?: string): string[] =>
  importSpecifiersOf(code).filter((specifier) => isForbiddenImport(specifier, fromPath));

describe("the blocks' boundary", () => {
  it("fails on a probe import of a screen, the router and an API module", () => {
    const probe = [
      'import Screen from "../../../views/plans/PlanScreen";',
      'import { useNavigate } from "react-router";',
      'import { getPlan } from "../../../api/plans";',
      'import { planToTrace } from "../../../lib/timeline/model";',
      'import { TraceTimeline } from "../../../design-system/patterns/timelines";',
      "export const used = [Screen, useNavigate, getPlan, planToTrace, TraceTimeline];",
    ].join("\n");
    expect(forbiddenImportsOf(probe)).toEqual([
      "../../../views/plans/PlanScreen",
      "react-router",
      "../../../api/plans",
    ]);
  });

  it("matches src/api by resolved relative path and by the @/api alias, not by an api segment", () => {
    expect(isForbiddenImport("@/api/plans")).toBe(true);
    expect(isForbiddenImport("../../../api/plans", "./cards/Probe/Probe.tsx")).toBe(true);
    expect(isForbiddenImport("../../lib/apiary/model", "./cards/Probe/Probe.tsx")).toBe(false);
    expect(isForbiddenImport("../../../design-system/components/apiary", "./cards/Probe/Probe.tsx")).toBe(false);
    expect(isForbiddenImport("@mui/material/Box")).toBe(false);
  });

  it("allows the design system, src/lib's pure helpers and MUI", () => {
    const probe = [
      'import Box from "@mui/material/Box";',
      'import { StateBadge } from "../../../design-system/components/feedback";',
      'import type { TimelinePlan } from "../../../lib/timeline/types";',
      "export const used = [Box, StateBadge];",
      "export type Used = TimelinePlan;",
    ].join("\n");
    expect(forbiddenImportsOf(probe)).toEqual([]);
  });

  it.each(Object.keys(sources).filter((path) => !isTestFile(path)))("%s imports no screen, router or API module", (path) => {
    expect(forbiddenImportsOf(sources[path], path), path).toEqual([]);
  });
});
