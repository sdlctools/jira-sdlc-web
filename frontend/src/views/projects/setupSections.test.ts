import { describe, expect, it } from "vitest";

import { LOCAL_KEYS, type CheckRow, type Secrets, type StatusCheck, type TeamConfig } from "../../api/setup";
import { ROW_TARGETS, isSetupSection, rowTarget, sectionBadges, setupPath, trialReady } from "./setupSections";

const row = (name: string, status: CheckRow["status"] = "FAIL", role: string | null = null): CheckRow => ({ name, status, detail: "", remedy: "", role });

const check = (sections: StatusCheck["sections"]): StatusCheck => ({
  id: 1, status: "done", requested_by: "", created: "", started: null, finished: null, plugin_root: "", plugin_sha: "", error: "",
  titles: {}, sections, base_sync: null,
});

const team = (values: Partial<TeamConfig["values"]> = {}, exists = true): TeamConfig => ({
  path: ".jst/jira-sdlc-tools.env", exists, submodules: [], branches: [], remote_branches: [], uncommitted: [],
  stack_branches: { base: "development", production: "main", error: "" },
  stack_members: { members: [], error: "" },
  values: {
    PROJECT_KEY: "DEM", STATUS_TODO: "To Do",
    STATUS_IN_PROGRESS: "In Progress", STATUS_IN_REVIEW: "In Review", STATUS_DONE: "Done", ...values,
  },
});

const secrets = (state: (key: string) => "set" | "placeholder" | "unset"): Secrets => ({
  path: ".jst/jira-sdlc-tools.local.env", exists: true, mode: "0600", private: true, ignored: true, tracked: false,
  keys: LOCAL_KEYS.map((key) => ({ key, state: state(key), secret: key.endsWith("TOKEN") })), credential_group: "none",
});
const ALL_SET = secrets(() => "set");

describe("the Setup sections", () => {
  it("are five, the checklist first, its address the bare /setup", () => {
    expect(isSetupSection("config")).toBe(true);
    expect(isSetupSection("nope")).toBe(false);
    expect(isSetupSection(undefined)).toBe(false);
    expect(setupPath("demo", "checklist")).toBe("/projects/demo/setup");
    expect(setupPath("demo", "stack")).toBe("/projects/demo/setup/stack");
    expect(setupPath("demo", "config", "setup-secrets-block")).toBe("/projects/demo/setup/config#setup-secrets-block");
  });

  it("pin which statuscheck row each form fixes, and none for a row no form fixes", () => {
    expect(Object.fromEntries(Object.entries(ROW_TARGETS).map(([name, target]) => [name, `${target.section}#${target.anchor}`]))).toEqual({
      jst_dir: "config#setup-team-block",
      env_config: "config#setup-team-block",
      base_branch: "stack#setup-runs-block",
      production_branch: "stack#setup-runs-block",
      repo_strategy: "config#setup-team-block",
      member_repo: "config#setup-team-block",
      jira_project: "config#setup-team-block",
      env_local: "config#setup-secrets-block",
      env_local_ignored: "config#setup-secrets-block",
      credentials: "config#setup-secrets-block",
      gh_auth: "config#setup-secrets-block",
      gh_repo_access: "config#setup-secrets-block",
      worktrees_dir: "config#setup-secrets-block",
      jira_account_url: "config#setup-secrets-block",
      jira_auth: "config#setup-secrets-block",
      stack_doc: "stack#setup-runs-block",
      stack: "stack#setup-runs-block",
      bootstrap: "stack#setup-runs-block",
    });
    expect(rowTarget("member_repo[jira-sdlc-web]", "github")?.section).toBe("config");
    // JSW-148, JSW-151: the branches are stack.d/stack.conf's, which the stack's survey writes; there is no branch_pair row.
    expect(rowTarget("base_branch", "github")?.section).toBe("stack");
    expect(rowTarget("branch_pair", "github")).toBeNull();
    for (const name of ["platform", "git_repo", "worktree", "branch", "current_pr", "instance"]) expect(rowTarget(name, "tooling")).toBeNull();
    // Each role's healthcheck row is its whole run: never a link, whatever its name.
    expect(rowTarget("executor", "healthcheck")).toBeNull();
    expect(rowTarget("stack", "healthcheck")).toBeNull();
  });
});

describe("the Setup sections' badges", () => {
  const input = { check: null, team: team(), secrets: ALL_SET, source: null, checkoutPresent: true };

  it("say nothing on a set-up project", () => {
    const badges = sectionBadges(input);
    for (const badge of Object.values(badges)) expect(badge).toEqual({ fails: 0, unset: 0, waiting: false });
  });

  it("count every failing row on the checklist, and each on the section that fixes it", () => {
    const badges = sectionBadges({
      ...input,
      check: check([
        { id: "tooling", state: "fail", rows: [row("platform"), row("jst_dir", "OK")] },
        { id: "github", state: "fail", rows: [row("gh_auth"), row("member_repo[web]"), row("worktrees_dir", "WARN")] },
        { id: "jira", state: "fail", rows: [row("jira_auth", "FAIL", "executor"), row("jira_auth", "FAIL", "reviewer")] },
        { id: "healthcheck", state: "fail", rows: [row("executor", "FAIL", "executor")] },
        { id: "issue", state: "info", rows: [row("stack"), row("instance")] },
      ]),
    });
    expect(badges.checklist.fails).toBe(8);
    expect(badges.config.fails).toBe(4);
    expect(badges.stack.fails).toBe(1);
    expect(badges.workers.fails + badges.merging.fails).toBe(0);
  });

  it("count the team file's keys left empty, and every one without the file", () => {
    expect(sectionBadges({ ...input, team: team({ PROJECT_KEY: "", STATUS_DONE: "" }) }).config.unset).toBe(2);
    expect(sectionBadges({ ...input, team: team({ PROJECT_KEY: "", STATUS_TODO: "", STATUS_IN_PROGRESS: "", STATUS_IN_REVIEW: "", STATUS_DONE: "" }, false) }).config.unset).toBe(5);
  });

  it("count the local file's credential keys unset or still the template's, while that file is their source", () => {
    const local = secrets((k) => (k === "GITHUB_PAT_TOKEN" ? "placeholder" : k === "JIRA_EXECUTOR_TOKEN" ? "unset" : "set"));
    expect(sectionBadges({ ...input, secrets: local }).config.unset).toBe(2);
    expect(sectionBadges({ ...input, secrets: local, source: { source: "project", profile: null, detail: "" } }).config.unset).toBe(2);
  });

  it("never count the local file's credential keys on a profile", () => {
    const empty = secrets((k) => (k === "WORKTREES_DIR" || k === "JIRA_ACCOUNT_URL" ? "set" : "unset"));
    const profile = { source: "profile" as const, profile: "acme", path: "", via: "", owners: ["acme"], detail: "" };
    expect(sectionBadges({ ...input, secrets: empty, source: profile }).config.unset).toBe(0);
    // Named in the team file, before a check has read it.
    expect(sectionBadges({ ...input, secrets: empty, team: team({ JST_CREDENTIALS: "acme" }) }).config.unset).toBe(0);
  });

  it("count the site only when neither file sets it", () => {
    const noSite = secrets((k) => (k === "JIRA_ACCOUNT_URL" ? "unset" : "set"));
    expect(sectionBadges({ ...input, secrets: noSite }).config.unset).toBe(1);
    expect(sectionBadges({ ...input, secrets: noSite, team: team({ JIRA_ACCOUNT_URL: "acme.atlassian.net" }) }).config.unset).toBe(0);
  });

  it("mark the stack waiting while the workflow trial can't run, and never without a checkout", () => {
    expect(trialReady(team())).toBe(true);
    expect(trialReady(team({ STATUS_IN_REVIEW: "" }))).toBe(false);
    expect(trialReady(null)).toBe(false);
    expect(sectionBadges({ ...input, team: team({ STATUS_IN_REVIEW: "" }) }).stack.waiting).toBe(true);
    expect(sectionBadges({ ...input, team: null, secrets: null, checkoutPresent: false }).stack).toEqual({ fails: 0, unset: 0, waiting: false });
  });
});
