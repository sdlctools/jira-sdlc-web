/** A playground's (JSW-122) pieces of text and its address, shared by the Instances tab, /active and its page. */

/** The plugin's rule for a name (`repos.sh playground`): lowercase letters, digits, single hyphens, 50 at most. */
export const PLAYGROUND_NAME = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
export const PLAYGROUND_NAME_MAX = 50;

export const validPlaygroundName = (name: string) => name.length <= PLAYGROUND_NAME_MAX && PLAYGROUND_NAME.test(name);

/** Its page: its stack and its changes per repo. */
export const playgroundPath = (slug: string, id: number) => `/projects/${encodeURIComponent(slug)}/playgrounds/${id}`;

/** How long ago it was made, as a short relative time in `language` ("3 hr. ago", "2 days ago"). */
export function ageText(created: string, now: number, language: string): string {
  const seconds = Math.max(0, Math.floor((now - new Date(created).getTime()) / 1000));
  const rtf = new Intl.RelativeTimeFormat(language, { numeric: "always", style: "short" });
  if (seconds < 60) return rtf.format(-seconds, "second");
  if (seconds < 3600) return rtf.format(-Math.floor(seconds / 60), "minute");
  if (seconds < 86400) return rtf.format(-Math.floor(seconds / 3600), "hour");
  return rtf.format(-Math.floor(seconds / 86400), "day");
}

/** A file status's kind (`repos.sh diff`'s letters): its first letter (`R100` → `R`), untracked `??` → `?`. */
export const kindOf = (status: string) => (status.startsWith("?") ? "?" : status.charAt(0).toUpperCase());

/** Files by top-level folder ("" for the repo's own top level, first; then the folders by name), each folder's files in
 * their order: the Changes tab's groups. */
export function groupByFolder<F extends { path: string }>(files: readonly F[]): { folder: string; files: F[] }[] {
  const groups = new Map<string, F[]>();
  for (const f of files) {
    const cut = f.path.indexOf("/");
    const folder = cut < 0 ? "" : f.path.slice(0, cut);
    groups.set(folder, [...(groups.get(folder) ?? []), f]);
  }
  return [...groups.entries()]
    .sort(([a], [b]) => (a === "" ? -1 : b === "" ? 1 : a.localeCompare(b)))
    .map(([folder, list]) => ({ folder, files: list }));
}
