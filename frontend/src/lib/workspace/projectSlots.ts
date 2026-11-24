/**
 * One colour per project, the same everywhere it appears: a project's series slot is its position
 * in the workspace's own project order (by slug, as the API lists them), never its rank in a
 * chart, so filtering or sorting a chart never repaints a project. An unknown slug has no slot.
 */
export function projectSlots(slugs: readonly string[]): (slug: string) => number | undefined {
  const bySlug = new Map([...slugs].sort().map((slug, index) => [slug, index]));
  return (slug) => bySlug.get(slug);
}
