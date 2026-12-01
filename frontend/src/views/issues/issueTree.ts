import type { Issue } from "../../api/types";

/**
 * The issues the filters leave, as a tree's rows (JSW-96): every match, and each match's epic and story above it when
 * they don't match themselves, so a match is never cut off from where it sits. While words are searched, the parents
 * a match sits under start open.
 */
export function treeOf(issues: readonly Issue[], matches: (issue: Issue) => boolean, searching: boolean) {
  const byKey = new Map(issues.map((i) => [i.key, i]));
  const matched = issues.filter(matches);
  const matchedKeys = new Set(matched.map((i) => i.key));
  const parents = new Map<string, Issue>();
  const open = new Set<string>();
  for (const issue of matched) {
    const seen = new Set([issue.key]);
    for (let up = byKey.get(issue.parent_key); up !== undefined && !seen.has(up.key); up = byKey.get(up.parent_key)) {
      seen.add(up.key);
      open.add(up.key);
      if (!matchedKeys.has(up.key)) parents.set(up.key, up);
    }
  }
  return { issues: [...matched, ...parents.values()], matched: matched.length, parents: parents.size, open: searching ? open : undefined };
}
