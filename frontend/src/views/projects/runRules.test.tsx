import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";

import { ApiError } from "../../api/client";
import type { Followup, RunAsk, SetupRun } from "../../api/setup";
import type { ToolRule, ToolRules } from "../../api/toolRules";
import { expectNoAxeViolations } from "../../test/axe";
import { ASK_DEFAULTS, RUN_DEFAULTS, served } from "../../test/runs";
import he from "../../locales/he";
import AppThemeWithLang from "../../theme/AppThemeWithLang";
import ToolRulesPanel from "../shared/ToolRulesPanel";
import RunAsks from "./AskCards";
import FollowupChoice from "./FollowupChoice";
import { RunAllowedTools, RunCostLine } from "./RunProfileField";

vi.mock("../../api/toolRules", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/toolRules")>()),
  getToolRules: vi.fn(),
  setToolRule: vi.fn(),
  clearToolRule: vi.fn(),
}));
import * as rulesApi from "../../api/toolRules";

const wrap = (node: ReactNode) => render(<AppThemeWithLang><MemoryRouter>{node}</MemoryRouter></AppThemeWithLang>);

const ask = (over: Partial<RunAsk> = {}): RunAsk => ({
  id: 7, kind: "permission", status: "pending", tool_use_id: "toolu_m", tool_name: "Monitor", input: { pid: 4 }, questions: [],
  answers: [], reply: "", note: "", decided_by: "", decided_at: null, expires_at: "2026-11-28T12:00:00Z",
  created: "2026-11-28T11:00:00Z", ...ASK_DEFAULTS, proposed_rule: "Monitor", ...over,
});

const run = (over: Partial<SetupRun> = {}): SetupRun => served({
  id: 128, kind: "executor", status: "done", requested_by: "s", note: "", created: "2026-11-28T11:00:00Z",
  started: "2026-11-28T11:00:05Z", finished: "2026-11-28T11:20:00Z", session_id: "5e1d", exit_code: 0, outcome: "", marker: "",
  pr_url: "", cost_usd: 12.16, error: "", waiting: 0, revises: 126, revisable: true, issue_key: "JSW-38", checkout_path: "/w",
  instance: 1, issue_keys: [], landing_review: null, profile: null, model: "", effort: "", ...RUN_DEFAULTS, ...over,
});

describe("a permission card's allows (JSW-38)", () => {
  it("allows for the run or the project with the card's rule, which the human can narrow", async () => {
    const user = userEvent.setup();
    const onAnswer = vi.fn().mockResolvedValue(undefined);
    wrap(<RunAsks asks={[ask({ tool_name: "WebFetch", input: { url: "https://docs.djangoproject.com/x" }, proposed_rule: "WebFetch(domain:docs.djangoproject.com)" })]} staff onAnswer={onAnswer} testId="asks" />);
    const card = screen.getByRole("group", { name: "The run asks to use WebFetch" });
    expect(within(card).getByRole("textbox", { name: "The rule to allow" })).toHaveValue("WebFetch(domain:docs.djangoproject.com)");
    await user.click(within(card).getByRole("button", { name: "Allow for this run" }));
    expect(onAnswer).toHaveBeenLastCalledWith(expect.objectContaining({ id: 7 }), { allow: true, note: "", scope: "run", rule: "WebFetch(domain:docs.djangoproject.com)" });
    await expectNoAxeViolations(card);
  });

  it("offers a Bash command only once, for this run by its exact string, or deny", async () => {
    const user = userEvent.setup();
    const onAnswer = vi.fn().mockResolvedValue(undefined);
    wrap(
      <RunAsks
        asks={[ask({ tool_name: "Bash", input: { command: "make test" }, proposed_rule: "Bash(make test)", proposed_rule_runs_code: true }),
          ask({ id: 8, tool_name: "Bash", input: { command: "ls /tmp" }, proposed_rule: "Bash(ls /tmp)" })]}
        staff
        onAnswer={onAnswer}
        testId="asks"
      />,
    );
    const card = screen.getByTestId("asks-7");
    expect(within(card).getAllByRole("button").map((b) => b.textContent)).toEqual(["Allow once", "Allow for this run", "Deny"]);
    expect(within(card).queryByRole("textbox", { name: "The rule to allow" })).not.toBeInTheDocument();
    expect(within(card).getByText(/by its exact string/)).toBeInTheDocument();
    expect(screen.getByTestId("asks-7-runs-code")).toHaveTextContent("runs whatever code the run has written");
    expect(screen.queryByTestId("asks-8-runs-code")).not.toBeInTheDocument();
    await user.click(within(card).getByRole("button", { name: "Allow for this run" }));
    expect(onAnswer).toHaveBeenLastCalledWith(expect.objectContaining({ id: 7 }), { allow: true, note: "", scope: "run" });
    await expectNoAxeViolations(card);
  });

  it("sends the project scope, and shows the server's refusal", async () => {
    const user = userEvent.setup();
    const onAnswer = vi.fn().mockRejectedValue(new ApiError(400, "the rule is for WebSearch, and this call is Monitor", { error: "the rule is for WebSearch, and this call is Monitor" }));
    wrap(<RunAsks asks={[ask()]} staff onAnswer={onAnswer} testId="asks" />);
    const field = screen.getByRole("textbox", { name: "The rule to allow" });
    await user.clear(field);
    await user.type(field, "WebSearch");
    await user.click(screen.getByRole("button", { name: "Allow for this project" }));
    expect(onAnswer).toHaveBeenLastCalledWith(expect.anything(), { allow: true, note: "", scope: "project", rule: "WebSearch" });
    expect(await screen.findByTestId("asks-7-refused")).toHaveTextContent("this call is Monitor");
  });

  it("offers neither on a call no rule fits, nor on a question", () => {
    wrap(
      <RunAsks
        asks={[ask({ id: 8, tool_name: "Edit", proposed_rule: "" }),
          ask({ id: 9, kind: "question", tool_name: "AskUserQuestion", proposed_rule: "",
            questions: [{ id: "q1", header: "Which", question: "Which?", multi: false, options: [{ label: "A", description: "" }] }] })]}
        staff
        onAnswer={vi.fn()}
        testId="asks"
      />,
    );
    expect(screen.queryByRole("button", { name: "Allow for this run" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Allow for this project" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Allow once" })).toBeInTheDocument();
  });

  it("says which rule allowed an ask with no card, and who set it when", () => {
    wrap(
      <RunAsks
        asks={[ask({ status: "allowed", decided_by: "rule:run:5", rule: "Monitor", allowed_by: { rule: "Monitor", source: "run", set_by: "ada", set_at: "2026-11-28T11:05:00Z" } }),
          ask({ id: 10, status: "allowed", decided_by: "human:ada", scope: "project", rule: "WebSearch", tool_name: "WebSearch" })]}
        staff
        onAnswer={vi.fn()}
        testId="asks"
      />,
    );
    expect(screen.getByTestId("asks-7-decided")).toHaveTextContent(/Monitor allowed by the rule Monitor, set for this run at .+ by ada/);
    expect(screen.getByTestId("asks-10-decided")).toHaveTextContent("WebSearch allowed by ada · and for the project from now on: WebSearch");
  });

  it("says in words what the app itself allowed: a run's read of its own saved output, a manager's jsw", () => {
    const own = (rule: string) => ({ rule, source: "own" as const, set_by: "", set_at: null });
    wrap(
      <RunAsks
        asks={[ask({ status: "allowed", tool_name: "Bash", decided_by: "rule:own:output", rule: "own-output", allowed_by: own("own-output") }),
          ask({ id: 11, status: "allowed", tool_name: "Bash", decided_by: "rule:own:jsw", rule: "jsw", allowed_by: own("jsw") })]}
        staff
        onAnswer={vi.fn()}
        testId="asks"
      />,
    );
    expect(screen.getByTestId("asks-7-decided").textContent).toBe("Bash allowed by the app: the run read its own saved output");
    expect(screen.getByTestId("asks-11-decided").textContent).toBe("Bash allowed by the app: the job's manager called jsw");
  });

  it("starts each decided line in Hebrew with a Hebrew word, so the line isn't laid out left to right", () => {
    const { allowedBy, deniedBy, allowedByRule: { own, ...rules } } = he.setup.asks;
    for (const line of [allowedBy, deniedBy, ...Object.values(rules), ...Object.values(own)]) expect(line).toMatch(/^[\u05d0-\u05ea]/);
  });
});

describe("a run's costs and allowed tools (JSW-38)", () => {
  it("shows a revision's own share beside the session's running total, and unknown as unknown", () => {
    const { rerender } = wrap(<RunCostLine run={run({ own_cost_usd: 2.47, session_cost_usd: 12.16 })} testId="cost" />);
    expect(screen.getByTestId("cost")).toHaveTextContent("$2.47 API-equivalent for this run · $12.16 for the session so far");
    rerender(<AppThemeWithLang><MemoryRouter><RunCostLine run={run({ own_cost_usd: null, session_cost_usd: 12.16 })} testId="cost" /></MemoryRouter></AppThemeWithLang>);
    expect(screen.getByTestId("cost")).toHaveTextContent("this run's own cost unknown · $12.16 for the session so far");
    expect(screen.getByTestId("cost")).not.toHaveTextContent("$12.16 API-equivalent for this run");
  });

  it("lists the rules a run was queued with and where each came from", () => {
    wrap(<RunAllowedTools run={run({ allowed_tools: [{ rule: "Bash", source: "fixed", id: null }, { rule: "Read", source: "fixed", id: null },
      { rule: "WebFetch(domain:docs.djangoproject.com)", source: "project", id: 3 }, { rule: "Monitor", source: "run", id: 7 }] })} testId="allowed" />);
    expect(screen.getByTestId("allowed")).toHaveTextContent("Allowed without asking: Bash, Read");
    expect(screen.getByTestId("allowed-project")).toHaveTextContent("WebFetch(domain:docs.djangoproject.com) from the project");
    expect(screen.getByTestId("allowed-run")).toHaveTextContent("Monitor allowed for this run");
  });
});

const FOLLOWUP = (over: Partial<Followup> = {}): Followup => ({
  measured: true, why: "", model: "claude-opus-5-5", priced: true, context: 190_000, turns: 20,
  last_request_at: "2026-11-28T11:00:00Z", last_request_source: "stream", warm_until: "2026-11-28T12:00:00Z",
  estimates: { resume: { first_warm: 0.038, first_cold: 1.52, per_turn: 0.06 },
    fresh: { first: 0.259, rediscovery: 0.21, rediscovery_turns: 8, per_turn: 0.026, context: 48_000 } },
  window_k_usd: null, resume_limits: { short: 200_000, long: 100_000 }, ...over,
});

describe("resume or start fresh (JSW-38)", () => {
  it("shows the countdown, the context, both estimates and the measured badge", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-11-28T11:23:00Z"));
    const user = userEvent.setup();
    wrap(<FollowupChoice runId={128} followup={FOLLOWUP()} testId="fu" />);
    expect(screen.getByRole("region", { name: "What resuming run 128 or starting fresh would cost" })).toBeInTheDocument();
    expect(screen.getByTestId("fu-cache")).toHaveTextContent("warm, 37 min left");
    expect(screen.getByTestId("fu-context")).toHaveTextContent("190K tokens");
    expect(screen.getByTestId("fu-first")).toHaveTextContent("$0.038 (warm; cold it would be $1.52)");
    expect(screen.getByTestId("fu-first")).toHaveTextContent("~$0.26, then ~$0.21 of rediscovery (8 turns)");
    expect(screen.getByTestId("fu")).toHaveAttribute("data-choice", "resume");
    expect(screen.getByTestId("fu-note")).toHaveTextContent("API-equivalent");
    // A long fix of a 190K session: §7 says fresh, with the hint.
    await user.click(screen.getByRole("radio", { name: "Long" }));
    expect(screen.getByTestId("fu")).toHaveAttribute("data-choice", "fresh");
    expect(screen.getByTestId("fu-why")).toHaveTextContent("Resume anyway if the fix depends on what run 128 decided.");
    await user.click(screen.getByRole("checkbox", { name: "The fix depends on what the session knows" }));
    expect(screen.getByTestId("fu")).toHaveAttribute("data-choice", "resume");
    await expectNoAxeViolations(screen.getByTestId("fu"));
    vi.useRealTimers();
  });

  it("reads cold after the cache's hour, and shows a share of the window with K", () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-11-28T12:05:00Z"));
    wrap(<FollowupChoice runId={128} followup={FOLLOWUP({ window_k_usd: 0.1 })} testId="fu" />);
    expect(screen.getByTestId("fu-cache")).toHaveTextContent("cold");
    expect(screen.getByTestId("fu-first")).toHaveTextContent("$1.52 (≈ 15% of the 5-hour window)");
    expect(screen.getByTestId("fu")).toHaveAttribute("data-choice", "fresh");
    vi.useRealTimers();
  });

  it("follows the session sizes staff set: a 382K session resumes warm under a 500K limit", () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-11-28T11:23:00Z"));
    wrap(<FollowupChoice runId={128} followup={FOLLOWUP({ context: 382_000, resume_limits: { short: 500_000, long: 250_000 } })} testId="fu" />);
    expect(screen.getByTestId("fu")).toHaveAttribute("data-choice", "resume");
    expect(screen.getByTestId("fu-why")).toHaveTextContent("small enough (up to 500K tokens)");
    vi.useRealTimers();
  });

  it("shows dollars only without K, and no estimate for a model without prices", () => {
    wrap(<FollowupChoice runId={128} followup={FOLLOWUP({ priced: false, estimates: null, model: "claude-x" })} testId="fu" />);
    expect(screen.getByTestId("fu-note")).toHaveTextContent("No prices for claude-x");
    expect(screen.queryByText(/5-hour window\)/)).not.toBeInTheDocument();
    expect(screen.getByTestId("fu-first")).not.toHaveTextContent("$");
  });
});

const rule = (over: Partial<ToolRule> = {}): ToolRule => ({
  id: 3, rule: "WebFetch(domain:docs.djangoproject.com)", level: "project", issue_key: "", allow: true, set_by: "ada",
  set_at: "2026-11-28T10:00:00Z", cleared_by: "", cleared_at: null, state: "active", source_ask: null, refused: "", uses: 0,
  last_used: null, ...over,
});
const RULES = (over: Partial<ToolRules> = {}): ToolRules => ({
  fixed: ["Bash", "Read", "Grep", "Glob", "Write", "Edit"], tools: ["Monitor", "WebFetch"], own_commands: [], project: [rule()], issue: [],
  effective: [rule()], history: [rule()], ...over,
});

describe("the allowed tools panel (JSW-38)", () => {
  beforeEach(() => vi.clearAllMocks());

  it("sets a project rule, and shows a refused one's reason", async () => {
    const user = userEvent.setup();
    vi.mocked(rulesApi.getToolRules).mockResolvedValue(RULES());
    vi.mocked(rulesApi.setToolRule).mockRejectedValueOnce(new ApiError(400, "NotebookEdit is disallowed for every run", { error: "NotebookEdit is disallowed for every run" }));
    vi.mocked(rulesApi.setToolRule).mockResolvedValue({ ...RULES({ project: [rule(), rule({ id: 4, rule: "Monitor" })] }), tool_rule: rule({ id: 4, rule: "Monitor" }) });
    wrap(<ToolRulesPanel slug="demo" staff testId="rules" />);
    expect(await screen.findByTestId("rules-fixed")).toHaveTextContent("Bash, Read, Grep, Glob, Write, Edit");
    expect(screen.getByTestId("rules-rule-3")).toHaveTextContent("WebFetch(domain:docs.djangoproject.com)");
    const field = screen.getByRole("textbox", { name: "Rule" });
    await user.type(field, "NotebookEdit");
    await user.click(screen.getByRole("button", { name: "Set the rule" }));
    expect(await screen.findByTestId("rules-refused")).toHaveTextContent("disallowed");
    await user.clear(field);
    await user.type(field, "Monitor");
    await user.click(screen.getByRole("button", { name: "Set the rule" }));
    expect(rulesApi.setToolRule).toHaveBeenLastCalledWith("demo", { rule: "Monitor", level: "project", allow: true });
    expect(await screen.findByTestId("rules-rule-4")).toHaveTextContent("Monitor");
    await expectNoAxeViolations(screen.getByTestId("rules"));
  });

  it("denies a project rule for one issue and says what is in force there", async () => {
    const user = userEvent.setup();
    vi.mocked(rulesApi.getToolRules).mockResolvedValue(RULES({ effective: [] , issue: [] }));
    vi.mocked(rulesApi.setToolRule).mockResolvedValue({ ...RULES({ effective: [], issue: [rule({ id: 5, level: "issue", issue_key: "JSW-38", allow: false })] }), tool_rule: rule({ id: 5 }) });
    wrap(<ToolRulesPanel slug="demo" issueKey="JSW-38" staff testId="rules" />);
    expect(await screen.findByTestId("rules-effective")).toHaveTextContent("none: every other tool asks.");
    await user.type(screen.getByRole("textbox", { name: "Rule" }), "WebFetch(domain:docs.djangoproject.com)");
    await user.click(screen.getByRole("radio", { name: "Deny" }));
    await user.click(screen.getByRole("button", { name: "Set the rule" }));
    expect(rulesApi.setToolRule).toHaveBeenLastCalledWith("demo", { rule: "WebFetch(domain:docs.djangoproject.com)", level: "issue", issue_key: "JSW-38", allow: false });
    expect(await screen.findByTestId("rules-rule-5-state")).toHaveTextContent("Denied");
  });

  it("marks an old Bash row as in force no more, and shows each rule's uses", async () => {
    vi.mocked(rulesApi.getToolRules).mockResolvedValue(RULES({
      project: [rule({ uses: 3, last_used: "2026-11-28T10:02:00Z" }), rule({ id: 6, rule: "Bash(npm run test:*)", refused: "a prefix leaks" })],
      effective: [rule()],
    }));
    wrap(<ToolRulesPanel slug="demo" staff testId="rules" />);
    expect(await screen.findByTestId("rules-rule-6-refused")).toHaveTextContent("In force no more: the check refuses it now. a prefix leaks");
    expect(screen.getByTestId("rules-rule-3-uses")).toHaveTextContent(/^used 3 times, last .+/);
    expect(screen.getByTestId("rules-rule-6-uses")).toHaveTextContent("used 0 times");
  });

  it("is read only without staff", async () => {
    vi.mocked(rulesApi.getToolRules).mockResolvedValue(RULES());
    wrap(<ToolRulesPanel slug="demo" staff={false} testId="rules" />);
    expect(await screen.findByTestId("rules-rule-3")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Set the rule" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Clear/ })).not.toBeInTheDocument();
  });
});
