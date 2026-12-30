import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";

vi.mock("../../api/setup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/setup")>()),
  getRun: vi.fn(),
}));
import * as setupApi from "../../api/setup";
import type { RunDetail } from "../../api/setup";
import type { IssueStage, IssueStageRun, IssueWork, Landing } from "../../api/types";
import i18n from "../../i18n";
import AppThemeWithLang from "../../theme/AppThemeWithLang";
import { expectNoAxeViolations } from "../../test/axe";
import { RUN_DEFAULTS } from "../../test/runs";
import IssueStages from "./IssueStages";

const stage = (over: Partial<IssueStage>): IssueStage => ({
  id: "executor", state: "next", tone: "", at: null, who: null, count: 0, run: null, landing: null, prs: [], doing: "",
  action: "", ask: null, station: null, reason: "", note: "", ...over,
});

const stageRun = (over: Partial<IssueStageRun>): IssueStageRun => ({
  id: 8, kind: "executor", role: "build", status: "done", outcome: "", marker: "", station: "hub", link: "", cost_usd: 1.2,
  created: "2026-11-29T08:00:00Z", finished: "2026-11-29T08:20:00Z", limit_resume: false, not_before: null, ...over,
});

const landing = (over: Partial<Landing>): Landing => ({
  id: 3, issue_key: "JSW-54", status: "done", requested_by: "admin", created: "2026-11-29T09:00:00Z", started: "2026-11-29T09:00:01Z",
  finished: "2026-11-29T09:02:00Z", steps: [{ step: "merge", ok: true, detail: "sdlctools/jira-sdlc-web#314 merged into development", at: "2026-11-29T09:01:00Z" }],
  merged: ["https://github.com/sdlctools/jira-sdlc-web/pull/314"], tips: [], error: "", after: [], resumes: null, resumed_by: null, ...over,
});

/** JSW-54 as the user saw it (2026-11-29): its member PR merged, the landing PR waiting for its merge. */
const STAGES: IssueStage[] = [
  stage({ id: "planned", state: "done", at: "2026-11-28T10:00:00Z", who: { name: "admin", kind: "user" }, count: 1, run: stageRun({ id: 2, kind: "assigner", role: "plan" }) }),
  stage({ id: "approved", state: "done", at: "2026-11-28T10:30:00Z", who: { name: "lead-3 for admin", kind: "agent" } }),
  stage({ id: "executor", state: "done", at: "2026-11-29T08:20:00Z", who: { name: "admin", kind: "user" }, count: 2, run: stageRun({}) }),
  stage({ id: "qa", state: "skipped", reason: "qa_none", note: "backend only" }),
  stage({ id: "reviewer", state: "done", at: "2026-11-29T08:40:00Z", who: { name: "admin", kind: "user" }, count: 3,
    run: stageRun({ id: 9, kind: "reviewer", role: "review", outcome: "approved", marker: "APPROVED — ops recover" }) }),
  stage({ id: "member_prs", state: "done", at: "2026-11-29T09:01:00Z", who: { name: "admin", kind: "user" }, landing: 3,
    prs: [{ url: "https://github.com/sdlctools/jira-sdlc-web/pull/314", slug: "sdlctools/jira-sdlc-web", number: 314 }] }),
  stage({ id: "landing_review", state: "done", at: "2026-11-29T09:10:00Z", who: { name: "the app (landing 3)", kind: "app" }, count: 1,
    run: stageRun({ id: 11, kind: "reviewer", role: "landing_review", outcome: "approved" }) }),
  stage({ id: "landing_pr", state: "now", action: "merge", prs: [{ url: "https://github.com/sdlctools/jira-sdlc/pull/50", slug: "sdlctools/jira-sdlc", number: 50 }] }),
  stage({ id: "done", state: "next" }),
];

const work = (stages: IssueStage[], over: Partial<IssueWork> = {}): IssueWork => ({
  key: "JSW-54", read_only: "",
  project: { slug: "jsw", name: "jira-sdlc workspace", jira_key: "JSW", jira_url: "coolapp-dev.atlassian.net" },
  issue: null, done_status: "Done", done: false, subtasks: [], story: false, parent_kind: "", instances: [], shown: null,
  runs: { assigner: [], executor: [], reviewer: [] }, landings: [landing({})], conversations: [],
  where: { branch: "", worktree: "" }, prs: [], cost: { usd: null, measured: 0, runs: 0 }, live: "", waiting_on: "",
  running: false, station_runs: [], stages, ...over,
});

const detail = (over: Partial<RunDetail>): RunDetail => ({
  id: 9, kind: "reviewer", status: "done", requested_by: "admin", note: "", created: "2026-11-29T08:30:00Z",
  started: "2026-11-29T08:30:05Z", finished: "2026-11-29T08:40:00Z", session_id: "5e1d", exit_code: 0, outcome: "approved",
  marker: "APPROVED — ops recover", pr_url: "", cost_usd: 3.1, error: "", waiting: 0, revises: null, revisable: false,
  issue_key: "JSW-54", checkout_path: "/w/worktree-JSW-54", instance: null, issue_keys: [], landing_review: null, profile: null,
  model: "", effort: "", ...RUN_DEFAULTS, own_cost_usd: 0.75,
  report: "## Verdict\n\nAPPROVED — ops recover", prs: [{ url: "https://github.com/sdlctools/jira-sdlc-web/pull/314", slug: "sdlctools/jira-sdlc-web", number: 314 }],
  usage: {}, asks: [], ...over,
} as RunDetail);

const show = (w: IssueWork) => render(
  <AppThemeWithLang>
    <MemoryRouter>
      <IssueStages work={w} when={(v) => v.slice(0, 16)} testId="issue-stages" />
    </MemoryRouter>
  </AppThemeWithLang>,
);

describe("IssueStages (JSW-57)", () => {
  beforeEach(() => {
    vi.mocked(setupApi.getRun).mockReset();
  });

  it("shows every stage in order: done with when and who, the skipped reason, the now stage's action linked to the Landing tab", async () => {
    show(work(STAGES));
    const list = screen.getByRole("list", { name: "The issue's stages" });
    const items = within(list).getAllByRole("listitem");
    expect(items.map((li) => li.dataset.testid)).toEqual([
      "issue-stages-planned", "issue-stages-approved", "issue-stages-executor", "issue-stages-qa", "issue-stages-reviewer",
      "issue-stages-member_prs", "issue-stages-landing_review", "issue-stages-landing_pr", "issue-stages-done",
    ]);
    expect(screen.getByTestId("issue-stages-member_prs")).toHaveAttribute("data-state", "done");
    expect(within(screen.getByTestId("issue-stages-member_prs")).getByRole("link", { name: "#314" })).toHaveAttribute("href", "https://github.com/sdlctools/jira-sdlc-web/pull/314");
    expect(screen.getByTestId("issue-stages-approved-who")).toHaveTextContent("lead-3 for admin");
    expect(screen.getByTestId("issue-stages-reviewer-count")).toHaveTextContent("3 runs");
    expect(screen.getByTestId("issue-stages-qa")).toHaveAttribute("data-state", "skipped");
    expect(screen.getByTestId("issue-stages-qa-reason")).toHaveTextContent("The executor said QA: none");
    expect(screen.getByTestId("issue-stages-qa-note")).toHaveTextContent("backend only");

    const now = screen.getByTestId("issue-stages-landing_pr");
    expect(now).toHaveAttribute("aria-current", "step");
    expect(now).toHaveAttribute("data-state", "warning");
    expect(within(now).getByRole("link", { name: "Merge #50" })).toHaveAttribute("href", "/issues/JSW-54/landing");
    expect(screen.getByTestId("issue-stages-done")).toHaveAttribute("data-state", "waiting");
    expect(within(screen.getByTestId("issue-stages-done")).queryByRole("link")).toBeNull();  // only the now stage acts
    await expectNoAxeViolations(list);
  });

  it("names the card a running stage waits on, and the station that runs another's", () => {
    show(work([
      stage({ id: "planned", state: "done" }),
      stage({ id: "executor", state: "now", doing: "running", action: "answer", ask: 53, run: stageRun({ status: "running", finished: null }) }),
      stage({ id: "reviewer", state: "next" }),
    ]));
    const now = screen.getByTestId("issue-stages-executor");
    expect(within(now).getByRole("link", { name: "Answer card 53" })).toHaveAttribute("href", "/issues/JSW-54/executor");
    expect(screen.getByTestId("issue-stages-executor-detail")).toHaveTextContent("Running");
  });

  it("asks for the review of the changes requested, the verdict under it, and says why a now stage failed", () => {
    show(work([
      stage({ id: "executor", state: "now", action: "revise", note: "CHANGES REQUESTED — the gate's row", run: stageRun({ id: 9, kind: "reviewer", role: "review", outcome: "changes_requested" }) }),
      stage({ id: "reviewer", state: "next", count: 1 }),
    ]));
    expect(within(screen.getByTestId("issue-stages-executor")).getByRole("link", { name: "Review the changes requested" })).toHaveAttribute("href", "/issues/JSW-54/executor");
    expect(screen.getByTestId("issue-stages-executor-note")).toHaveTextContent("CHANGES REQUESTED — the gate's row");
  });

  it.each([
    [{ why: "limit" as const, by: "", resets_at: "2026-11-29T20:10:00Z" }, "resume" as const, "Stopped: usage limit, resets 2026-11-29T20:10", "Resume it after the reset"],
    [{ why: "cancelled" as const, by: "ada", resets_at: null }, "continue" as const, "Cancelled by ada.", "Continue it"],
  ])("says what stopped the now stage's run, which waits and didn't fail (%#, JSW-177)", (stopped, action, says, asks) => {
    show(work([
      stage({ id: "executor", state: "now", action, stopped, run: stageRun({ status: stopped.why === "limit" ? "failed" : "cancelled" }) }),
      stage({ id: "reviewer", state: "next" }),
    ]));
    const now = screen.getByTestId("issue-stages-executor");
    expect(now).toHaveAttribute("data-state", "warning");  // never "failed", the red one
    expect(screen.getByTestId("issue-stages-executor-stopped")).toHaveTextContent(says);
    expect(within(now).getByRole("link", { name: asks })).toHaveAttribute("href", "/issues/JSW-54/executor");
  });

  it("links Done to Jira, and a merge outside the app says so", () => {
    show(work([
      stage({ id: "pr_merged", state: "done", reason: "outside", at: "2026-11-29T09:00:00Z" }),
      stage({ id: "done", state: "now", action: "done" }),
    ]));
    expect(screen.getByTestId("issue-stages-pr_merged-reason")).toHaveTextContent("Merged outside the app");
    expect(within(screen.getByTestId("issue-stages-done")).getByRole("link", { name: "Move it to Done in Jira" }))
      .toHaveAttribute("href", "https://coolapp-dev.atlassian.net/browse/JSW-54");
  });

  it("opens a done stage's run summary in a dialog: outcome, report, PRs, cost, a link to its role's tab", async () => {
    const user = userEvent.setup();
    vi.mocked(setupApi.getRun).mockResolvedValue(detail({}));
    show(work(STAGES));
    await user.click(screen.getByRole("button", { name: "Reviewer Done" }));
    const dialog = await screen.findByRole("dialog", { name: "Reviewer" });
    expect(setupApi.getRun).toHaveBeenCalledWith(9);
    await waitFor(() => expect(within(dialog).getByText("APPROVED — ops recover", { selector: "td, dd, span, div" })).toBeInTheDocument());
    expect(within(dialog).getByTestId("issue-stages-summary-run-cost")).toHaveTextContent("$0.75");
    expect(within(dialog).getByRole("link", { name: "sdlctools/jira-sdlc-web/pull/314" })).toBeInTheDocument();
    expect(within(dialog).getByRole("heading", { name: "Verdict" })).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: "The Reviewer tab: its full transcript" })).toHaveAttribute("href", "/issues/JSW-54/reviewer");
    await expectNoAxeViolations(dialog);
    await user.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("opens a merge stage's landing: its steps, without a run to read", async () => {
    const user = userEvent.setup();
    show(work(STAGES));
    await user.click(screen.getByRole("button", { name: "Member PRs merged Done" }));
    const dialog = await screen.findByRole("dialog", { name: "Member PRs merged" });
    expect(within(dialog).getByTestId("issue-stages-summary-landing")).toBeInTheDocument();
    expect(setupApi.getRun).not.toHaveBeenCalled();
    expect(within(dialog).getByRole("link", { name: "The Landing tab: its full transcript" })).toHaveAttribute("href", "/issues/JSW-54/landing");
  });

  it("shows nothing for a server before it, and reads in Hebrew", async () => {
    const { unmount } = show(work([], { stages: undefined }));
    expect(screen.queryByRole("list")).toBeNull();
    unmount();
    await i18n.changeLanguage("he");
    show(work(STAGES));
    expect(screen.getByRole("list", { name: "השלבים של המשימה" })).toBeInTheDocument();
    expect(within(screen.getByTestId("issue-stages-landing_pr")).getByRole("link", { name: "למזג את #50" })).toBeInTheDocument();
  });
});

