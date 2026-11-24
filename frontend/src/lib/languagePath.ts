import { defaultLanguage, supportedLanguages, type AppLanguage } from "../languages";

/**
 * **The language in the address** — every route answers under a language's
 * prefix (`/he/items`), and the default language's pages are unprefixed.
 * The URL decides what a page is in: a Hebrew link opens in Hebrew for
 * whoever follows it.
 *
 * The prefix sits **between the deployment's base and the app's routes**: it
 * is the router's `basename` (`routerBasename`), so the app's own links —
 * `<Link to="/items">`, a `navigate`, the nav registries — resolve under
 * it with no edit. Pure, over pathnames: the boot (`src/i18n.ts`), the router
 * (`src/App.tsx`) and the language switch all read these.
 *
 * Terms: the **base** is Vite's `base` (`import.meta.env.BASE_URL`, `/` by
 * default, ending in a slash); an **app path** is a pathname under it,
 * `/`-led — `/he/items`.
 */

/** The languages that take a prefix — every one but the default. */
export const prefixedLanguages: readonly AppLanguage[] = supportedLanguages.filter((language) => language !== defaultLanguage);

/** A pathname under the base, `/`-led — `/app/he/x` → `/he/x`. A pathname outside the base is the base itself, `/`. */
export const appPathOf = (pathname: string, base: string): string => {
  const root = base.endsWith("/") ? base : `${base}/`;
  if (pathname === root.slice(0, -1)) return "/";
  return pathname.startsWith(root) ? `/${pathname.slice(root.length)}` : "/";
};

/** The prefix an app path starts with — `he` for `/he/x` and `/he` — or `undefined` for none. A language the app does not ship is no prefix. */
export const languagePrefixOf = (appPath: string): AppLanguage | undefined => {
  const first = appPath.split("/")[1] ?? "";
  return prefixedLanguages.find((language) => language === first);
};

/** An app path without its language prefix — `/he/items` → `/items`, `/he` → `/`. */
export const unprefixedAppPath = (appPath: string): string => {
  const language = languagePrefixOf(appPath);
  if (language === undefined) return appPath;
  const rest = appPath.slice(language.length + 1);
  return rest === "" ? "/" : rest;
};

/** An unprefixed app path in a language — `/items` → `/he/items`, `/` → `/he/`; the default language's is the path itself. */
export const localizedAppPath = (appPath: string, language: AppLanguage): string =>
  language === defaultLanguage ? appPath : `/${language}${appPath}`;

/**
 * **The router's `basename`** for a language: the base for the default one,
 * the base and the prefix for another — `/he`, with no trailing slash, so
 * `/he` matches as `/` and `/hello` does not.
 */
export const routerBasename = (base: string, language: AppLanguage): string =>
  language === defaultLanguage ? base : `${base.endsWith("/") ? base : `${base}/`}${language}`;

/**
 * **The same place in another language** — the URL the language switch moves
 * to: its path re-prefixed, its query and hash kept.
 */
export const switchedLanguageUrl = (
  location: { pathname: string; search: string; hash: string },
  base: string,
  language: AppLanguage,
): string => {
  const root = base.endsWith("/") ? base : `${base}/`;
  const path = localizedAppPath(unprefixedAppPath(appPathOf(location.pathname, base)), language);
  return `${root}${path.slice(1)}${location.search}${location.hash}`;
};
