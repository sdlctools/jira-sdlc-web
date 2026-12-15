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
