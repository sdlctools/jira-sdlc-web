import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";

import { ApiError } from "../../api/client";
import type { RunLimitKind, RunLimitRow, RunLimits } from "../../api/runLimits";
import { expectNoAxeViolations } from "../../test/axe";
import AppThemeWithLang from "../../theme/AppThemeWithLang";
import RunLimitsPanel from "./RunLimitsPanel";

vi.mock("../../api/runLimits", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/runLimits")>()),
  getRunLimits: vi.fn(),
  setRunLimit: vi.fn(),
  clearRunLimit: vi.fn(),
}));
import * as limitsApi from "../../api/runLimits";

const wrap = (node: ReactNode) => render(<AppThemeWithLang><MemoryRouter>{node}</MemoryRouter></AppThemeWithLang>);

const DEFAULTS = { survey: 45, stack: 90, executor: 120, assigner: 60, reviewer: 60, qa: 45, handover: 20, manager: 90, agent: 60 } as const;
type Kind = keyof typeof DEFAULTS;
const BY = { set_by: "ada", set_at: "2026-12-08T10:00:00Z" };
const kinds = (time: Partial<Record<Kind, number | null>> = {}, context: Partial<Record<Kind, number>> = {}): RunLimitKind[] =>
  (Object.keys(DEFAULTS) as Kind[]).map((kind) => ({
    kind,
    time: kind in time ? { default: DEFAULTS[kind], set: true, value: time[kind] ?? null, ...BY } : { default: DEFAULTS[kind], set: false, value: DEFAULTS[kind], set_by: "", set_at: null },
    context: kind === "handover" ? null
      : kind in context ? { default: 900_000, set: true, value: context[kind] as number, ...BY } : { default: 900_000, set: false, value: 900_000, set_by: "", set_at: null },
  }));
const row = (over: Partial<RunLimitRow> = {}): RunLimitRow => ({
  id: 9, kind: "executor", what: "time", minutes: 180, tokens: null, ...BY, cleared_by: "", cleared_at: null, state: "active", ...over,
});
const LIMITS = (over: Partial<RunLimits> = {}): RunLimits =>
  ({ kinds: kinds(), minutes: { min: 5, max: 1440 }, tokens: { min: 100_000, max: 5_000_000 }, history: [], ...over });
const answer = (over: Partial<RunLimits> = {}) => ({ ...LIMITS(over), run_limit: row() });

describe("the run limits panel", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows every kind's two limits, and sets the minutes and the tokens, each when it changed", async () => {
    const user = userEvent.setup();
    vi.mocked(limitsApi.getRunLimits).mockResolvedValue(LIMITS());
    vi.mocked(limitsApi.setRunLimit).mockResolvedValueOnce(answer({ kinds: kinds({ executor: 180 }) }))
      .mockResolvedValueOnce(answer({ kinds: kinds({ executor: 180 }, { executor: 700_000 }) }));
    wrap(<RunLimitsPanel slug="demo" staff testId="limits" />);
    expect(await screen.findByTestId("limits-kind-executor-state")).toHaveTextContent("Defaults");
    const minutes = screen.getByRole("spinbutton", { name: "Notice, minutes: Executor" });
    const tokens = screen.getByRole("spinbutton", { name: "Thousand tokens: Executor" });
    const save = screen.getByRole("button", { name: "Save the Executor limits" });
    expect([(minutes as HTMLInputElement).value, (tokens as HTMLInputElement).value]).toEqual(["120", "900"]);
    expect(save).toBeDisabled();  // nothing changed
    await user.clear(tokens);
    expect(save).toBeDisabled();  // a conversation always has a limit
    await user.type(tokens, "7");
    expect(screen.getByText("Whole thousands, 100 to 5,000")).toBeInTheDocument();
    expect(save).toBeDisabled();
    await user.type(tokens, "00");
    await user.clear(minutes);
    await user.type(minutes, "180");
    await user.click(save);
    expect(vi.mocked(limitsApi.setRunLimit).mock.calls).toEqual([["demo", "executor", { minutes: 180 }], ["demo", "executor", { tokens: 700_000 }]]);
    const state = await screen.findByText(/Notice set by ada/);
    expect(state).toHaveTextContent("(default 120 min). Conversation set by ada");
    expect(screen.getByTestId("limits-kind-handover-no-context")).toHaveTextContent("No limit: it only writes a brief");
    await expectNoAxeViolations(screen.getByTestId("limits"));
  });

  it("an empty minutes field is no notice, and a refusal is said with its reason", async () => {
    const user = userEvent.setup();
    vi.mocked(limitsApi.getRunLimits).mockResolvedValue(LIMITS());
    vi.mocked(limitsApi.setRunLimit).mockRejectedValueOnce(new ApiError(400, "nope", { error: "a wipe is under way" }))
      .mockResolvedValueOnce(answer({ kinds: kinds({ qa: null }) }));
    wrap(<RunLimitsPanel slug="demo" staff testId="limits" />);
    await user.clear(await screen.findByRole("spinbutton", { name: "Notice, minutes: QA" }));
    await user.click(screen.getByRole("button", { name: "Save the QA limits" }));
    expect(limitsApi.setRunLimit).toHaveBeenLastCalledWith("demo", "qa", { minutes: null });
    expect(await screen.findByTestId("limits-refused")).toHaveTextContent("a wipe is under way");
    await user.click(screen.getByRole("button", { name: "Save the QA limits" }));
    expect(await screen.findByText(/Notice set by ada/)).toBeInTheDocument();
    expect(screen.getByRole("spinbutton", { name: "Notice, minutes: QA" })).toHaveValue(null);
  });

  it("restores a kind's defaults, both of them, and keeps the changes in its history", async () => {
    const user = userEvent.setup();
    const cleared = row({ cleared_by: "s", cleared_at: "2026-12-08T11:00:00Z", state: "cleared" });
    const tokens = row({ id: 10, what: "context", minutes: null, tokens: 700_000, cleared_by: "s", cleared_at: "2026-12-08T11:00:00Z", state: "cleared" });
    vi.mocked(limitsApi.getRunLimits).mockResolvedValue(LIMITS({ kinds: kinds({ executor: 180 }, { executor: 700_000 }), history: [row()] }));
    vi.mocked(limitsApi.clearRunLimit).mockResolvedValue(answer({ history: [tokens, cleared, row({ id: 8, minutes: null })] }));
    wrap(<RunLimitsPanel slug="demo" staff testId="limits" />);
    await user.click(await screen.findByRole("button", { name: "Restore the default Executor limits" }));
    expect(vi.mocked(limitsApi.clearRunLimit).mock.calls).toEqual([["demo", "executor", "time"], ["demo", "executor", "context"]]);
    expect(await screen.findByTestId("limits-kind-executor-state")).toHaveTextContent("Defaults");
    expect(screen.queryByTestId("limits-kind-executor-clear")).toBeNull();
    await user.click(screen.getByRole("button", { name: /History/ }));
    expect(screen.getByTestId("limits-history-9")).toHaveTextContent(/^Executor · Notice after 180 min · set by ada.*cleared by s/);
    expect(screen.getByTestId("limits-history-10")).toHaveTextContent("Executor · Up to 700,000 tokens · set by ada");
    expect(screen.getByTestId("limits-history-8")).toHaveTextContent("Executor · No notice · set by ada");
  });

  it("is read only without a staff session: the limits in force, nothing to edit", async () => {
    vi.mocked(limitsApi.getRunLimits).mockResolvedValue(LIMITS({ kinds: kinds({ qa: 30 }) }));
    wrap(<RunLimitsPanel slug="demo" staff={false} testId="limits" />);
    expect(await screen.findByTestId("limits-kind-qa-minutes-value")).toHaveTextContent("Notice after 30 min");
    expect(screen.getByTestId("limits-kind-executor-tokens-value")).toHaveTextContent("Up to 900,000 tokens");
    expect(screen.queryByRole("spinbutton")).toBeNull();
    expect(screen.queryByRole("button", { name: /Save|Restore/ })).toBeNull();
  });
});
