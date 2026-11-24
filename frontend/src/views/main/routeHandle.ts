import type { UIMatch } from "react-router";

/**
 * What a route may tell the shell through its `handle` (react-router's
 * per-route data, read by `Layout.tsx` with `useMatches`). Optional: a route
 * with no handle gets the shell it always had.
 */
export type ShellHandle = {
  /**
   * The screen's name — a catalog key (`pages.*`). The shell makes the page
   * title of it ("Items — My App"), names the `main`
   * landmark by it and renders it as the page's `h1`. It is also the
   * screen's identity: a navigation between two routes with the same title
   * (a Settings tab to another) stays on the screen and leaves the focus
   * where it was.
   */
  title?: string;
  /**
   * `"collapsed"`: the screen needs the room — it opens with the sidebar
   * narrowed to its rail of icons, whatever the reader's standing choice
   * (`sidebarState.ts`). They can widen it there; leaving the screen restores
   * their own. A parent route's request covers its children.
   */
  sidebar?: "collapsed";
};

const handleOf = (match: UIMatch): ShellHandle | undefined => match.handle as ShellHandle | undefined;

/** Whether any matched route asks for the collapsed sidebar. */
export const asksCollapsedSidebar = (matches: readonly UIMatch[]): boolean =>
  matches.some((match) => handleOf(match)?.sidebar === "collapsed");

/** The deepest matched route's title key, or `undefined` for a route that names none. */
export const titleKeyOf = (matches: readonly UIMatch[]): string | undefined =>
  matches.reduce<string | undefined>((key, match) => handleOf(match)?.title ?? key, undefined);

/**
 * Which screen the reader is on, for the focus: the route's title key — so a
 * query string or a Settings tab stays on the screen — else its path.
 */
export const screenIdOf = (matches: readonly UIMatch[]): string =>
  titleKeyOf(matches) ?? matches[matches.length - 1]?.pathname ?? "";

/**
 * **The page title**: the most specific first, the app last — "Sample one —
 * Item — My App". `heading` is the same without the app's
 * name: the page's `h1` and its `main` landmark's name.
 */
export const pageTitleOf = (
  screen: string | undefined,
  detail: string | undefined,
  app: string,
): { title: string; heading: string } => {
  const parts = [detail, screen].filter((part): part is string => part !== undefined && part !== "");
  const heading = parts.length === 0 ? app : parts.join(" — ");
  return { heading, title: parts.length === 0 ? app : `${heading} — ${app}` };
};
