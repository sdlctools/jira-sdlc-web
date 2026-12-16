import { CREDENTIAL_KEYS } from "../../api/credentialProfiles";
import { TEAM_KEYS, type CredentialSource, type Secrets, type StatusCheck, type TeamConfig } from "../../api/setup";

/**
 * **The Setup tab's sections** (JSW-49), each its own segment of `/projects/:slug/setup/:section`, in the strip's
 * order: the checklist first, which is where a bare `/setup` and an unknown section land.
 */
export const SETUP_SECTIONS = ["checklist", "config", "stack", "workers", "merging"] as const;
export type SetupSection = (typeof SETUP_SECTIONS)[number];

export const isSetupSection = (section: string | undefined): section is SetupSection =>
  SETUP_SECTIONS.includes(section as SetupSection);

/** A section's address; the checklist's is the bare `/setup`, which the project's own Setup tab links to. */
export const setupPath = (slug: string, section: SetupSection, anchor?: SetupAnchor) =>
  `/projects/${slug}/setup${section === "checklist" ? "" : `/${section}`}${anchor === undefined ? "" : `#${anchor}`}`;

/** The part of a section that fixes a row: the id of its block on the page. */
export type SetupAnchor = "setup-team-block" | "setup-secrets-block" | "setup-runs-block";
export type RowTarget = { section: SetupSection; anchor: SetupAnchor };

const TEAM: RowTarget = { section: "config", anchor: "setup-team-block" };
const SECRETS: RowTarget = { section: "config", anchor: "setup-secrets-block" };
const RUNS: RowTarget = { section: "stack", anchor: "setup-runs-block" };

/**
 * **Where a statuscheck row is fixed in the app**, by its name (`member_repo[x]` as `member_repo`). The team config
 * form writes `.jst/jira-sdlc-tools.env` (the key, the statuses, the members) and pushes the base branch; the secrets
 * form writes the local file (the PAT, the role credentials, the site, the worktrees folder) or picks the
 * credentials' profile; the stack's runs write `stack.d/STACK.md` (the base and production branch among it, JSW-148)
 * and `./stack` (the stack plugin's, JSW-132). A row no form here
 * fixes (the platform, the repository itself, the rows about running an issue, each role's healthcheck) is absent: it
 * has no link and counts only on the checklist.
 */
export const ROW_TARGETS: Readonly<Record<string, RowTarget>> = {
  jst_dir: TEAM,
  env_config: TEAM,
  // The branches are stack.d/STACK.md's (JSW-148): the stack's survey records them, so its runs fix the rows.
  base_branch: RUNS,
  production_branch: RUNS,
  repo_strategy: TEAM,
  member_repo: TEAM,
  jira_project: TEAM,
  env_local: SECRETS,
  env_local_ignored: SECRETS,
  credentials: SECRETS,
  gh_auth: SECRETS,
  gh_repo_access: SECRETS,
  worktrees_dir: SECRETS,
  jira_account_url: SECRETS,
  jira_auth: SECRETS,
  stack_doc: RUNS,
  stack: RUNS,
  bootstrap: RUNS,
};

/** The healthcheck's rows are each role's whole run, not a row of its own: never linked. */
export const rowTarget = (name: string, sectionId: string): RowTarget | null =>
  sectionId === "healthcheck" ? null : (ROW_TARGETS[name.split("[", 1)[0]] ?? null);

/** What a section's tab says needs doing: its failing rows, its required values not set, or a step waiting on another. */
export type SectionBadge = { fails: number; unset: number; waiting: boolean };
const NONE: SectionBadge = { fails: 0, unset: 0, waiting: false };

/** Ready to try the workflow: the team file names the key and the four statuses. */
export const trialReady = (team: TeamConfig | null) =>
  team !== null && team.exists && ["PROJECT_KEY", "STATUS_TODO", "STATUS_IN_PROGRESS", "STATUS_IN_REVIEW", "STATUS_DONE"]
    .every((k) => team.values[k as keyof TeamConfig["values"]] !== "");

type BadgeInput = {
  /** The latest check, as the checklist follows it. */
  check: StatusCheck | null;
  /** The saved team config, as the form last wrote it; null without a checkout. */
  team: TeamConfig | null;
  /** The local file's keys, as the secrets form last wrote them; null without a checkout. */
  secrets: Secrets | null;
  /** The credentials' source, as the latest check (else the setup) read it. */
  source: CredentialSource | null;
  checkoutPresent: boolean;
};

const isUnset = (secrets: Secrets, key: string) => {
  const state = secrets.keys.find((k) => k.key === key)?.state;
  return state === "unset" || state === "placeholder";
};

/**
 * **Each section's badge.** The checklist counts every failing row it shows; a section counts the failing rows it
 * fixes (`ROW_TARGETS`) and, for the config, the values a form there must set: the team file's keys left empty, and
 * the local file's credential keys unset or still the template's — only while that file is their source. On a
 * credential profile (statuscheck's `credentials` row reads one, or the team file names one) the local file's
 * credential keys are meant to be empty, never a badge. The site counts only when neither file sets it. The stack
 * waits on a team config the workflow trial can't run without.
 */
export function sectionBadges({ check, team, secrets, source, checkoutPresent }: BadgeInput): Record<SetupSection, SectionBadge> {
  const badges = Object.fromEntries(SETUP_SECTIONS.map((s) => [s, { ...NONE }])) as Record<SetupSection, SectionBadge>;
  for (const section of check?.sections ?? []) {
    for (const row of section.rows) {
      if (row.status !== "FAIL") continue;
      badges.checklist.fails += 1;
      const target = rowTarget(row.name, section.id);
      if (target !== null) badges[target.section].fails += 1;
    }
  }
  if (team !== null) badges.config.unset += TEAM_KEYS.filter((k) => team.values[k] === "").length;
  if (secrets !== null) {
    const onProfile = source?.source === "profile" || (team?.values.JST_CREDENTIALS ?? "") !== "";
    if (!onProfile) badges.config.unset += CREDENTIAL_KEYS.filter((k) => isUnset(secrets, k)).length;
    if ((team?.values.JIRA_ACCOUNT_URL ?? "") === "" && isUnset(secrets, "JIRA_ACCOUNT_URL")) badges.config.unset += 1;
  }
  badges.stack.waiting = checkoutPresent && !trialReady(team);
  return badges;
}
