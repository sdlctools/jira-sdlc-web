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
const kinds = (over: Partial<Record<keyof typeof DEFAULTS, number>> = {}): RunLimitKind[] =>
  (Object.keys(DEFAULTS) as (keyof typeof DEFAULTS)[]).map((kind) => ({
    kind, default_min: DEFAULTS[kind], minutes: over[kind] ?? null, effective_min: over[kind] ?? DEFAULTS[kind],
    id: over[kind] === undefined ? null : 9, set_by: over[kind] === undefined ? "" : "ada",
    set_at: over[kind] === undefined ? null : "2026-12-08T10:00:00Z",
  }));
const row = (over: Partial<RunLimitRow> = {}): RunLimitRow => ({
  id: 9, kind: "executor", minutes: 180, set_by: "ada", set_at: "2026-12-08T10:00:00Z", cleared_by: "", cleared_at: null,
  state: "active", ...over,
});
const LIMITS = (over: Partial<RunLimits> = {}): RunLimits => ({ kinds: kinds(), min: 5, max: 480, history: [], ...over });

describe("the run time limits panel (JSW-114)", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows every kind on its default, and sets one in range after a refused one", async () => {
    const user = userEvent.setup();
    vi.mocked(limitsApi.getRunLimits).mockResolvedValue(LIMITS());
    vi.mocked(limitsApi.setRunLimit).mockRejectedValueOnce(new ApiError(400, "nope", { error: "minutes must be between 5 and 480" }));
    vi.mocked(limitsApi.setRunLimit).mockResolvedValue({ ...LIMITS({ kinds: kinds({ executor: 180 }), history: [row()] }), run_limit: row() });
    wrap(<RunLimitsPanel slug="demo" staff testId="limits" />);
    expect(await screen.findByTestId("limits-kind-executor-state")).toHaveTextContent("Default: 120 min");
    expect(screen.getByTestId("limits-kind-handover-state")).toHaveTextContent("Default: 20 min");
    const field = screen.getByRole("spinbutton", { name: "Executor limit, minutes" });
    const save = screen.getByRole("button", { name: "Save the Executor limit" });
    expect(save).toBeDisabled();  // nothing changed
    await user.type(field, "1000");
    expect(save).toBeDisabled();  // out of range: the field says so
    expect(screen.getByText("Whole minutes, 5 to 480")).toBeInTheDocument();
    await user.clear(field);
    await user.type(field, "180");
    await user.click(save);
    expect(limitsApi.setRunLimit).toHaveBeenLastCalledWith("demo", "executor", 180);
    expect(await screen.findByTestId("limits-refused")).toHaveTextContent("minutes must be between 5 and 480");
    await user.click(save);
    expect(await screen.findByTestId("limits-kind-executor-state")).toHaveTextContent("180 min (default 120), set by ada");
    await expectNoAxeViolations(screen.getByTestId("limits"));
  });

  it("restores a kind's default, and keeps the change in its history", async () => {
    const user = userEvent.setup();
    vi.mocked(limitsApi.getRunLimits).mockResolvedValue(LIMITS({ kinds: kinds({ executor: 180 }), history: [row()] }));
    const cleared = row({ cleared_by: "s", cleared_at: "2026-12-08T11:00:00Z", state: "cleared" });
    vi.mocked(limitsApi.clearRunLimit).mockResolvedValue({ ...LIMITS({ history: [cleared] }), run_limit: cleared });
    wrap(<RunLimitsPanel slug="demo" staff testId="limits" />);
    expect(await screen.findByRole("spinbutton", { name: "Executor limit, minutes" })).toHaveValue(180);
    await user.click(screen.getByRole("button", { name: "Restore the default Executor limit" }));
    expect(limitsApi.clearRunLimit).toHaveBeenLastCalledWith("demo", "executor");
    expect(await screen.findByTestId("limits-kind-executor-state")).toHaveTextContent("Default: 120 min");
    expect(screen.queryByTestId("limits-kind-executor-clear")).toBeNull();
    await user.click(screen.getByRole("button", { name: /History/ }));
    expect(screen.getByTestId("limits-history-9")).toHaveTextContent("Executor · 180 min · set by ada");
    expect(screen.getByTestId("limits-history-9")).toHaveTextContent("cleared by s");
  });

  it("is read only without a staff session: the limits in force, nothing to edit", async () => {
    vi.mocked(limitsApi.getRunLimits).mockResolvedValue(LIMITS({ kinds: kinds({ qa: 30 }) }));
    wrap(<RunLimitsPanel slug="demo" staff={false} testId="limits" />);
    expect(await screen.findByTestId("limits-kind-qa-value")).toHaveTextContent("30 min");
    expect(screen.getByTestId("limits-kind-executor-value")).toHaveTextContent("120 min");
    expect(screen.queryByRole("spinbutton")).toBeNull();
    expect(screen.queryByRole("button", { name: /Save|Restore/ })).toBeNull();
  });
});
