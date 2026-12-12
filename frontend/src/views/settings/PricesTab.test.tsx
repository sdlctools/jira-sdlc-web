import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import type { Prices } from "../../api/prices";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/prices", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/prices")>()),
  getPrices: vi.fn(),
  savePrices: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as pricesApi from "../../api/prices";

const signIn = (staff: boolean) =>
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });

const PRICES: Prices = {
  models: [
    { model: "claude-opus-5-5", input: 4, cache_read: 0.2, cache_write_5m: 5, cache_write_1h: 8, output: 20, context_window: 1_000_000 },
    { model: "claude-sonnet-5-5", input: 2, cache_read: 0.1, cache_write_5m: 2.5, cache_write_1h: 4, output: 10 },
  ],
  window_k_usd: null, resume_short_max_tokens: 200_000, resume_long_max_tokens: 100_000,
  resume_defaults: { short: 200_000, long: 100_000 }, window_updated_by: "", window_updated: null,
  context_warn_pct: 70, context_high_pct: 85, context_defaults: { warn: 70, high: 85 },
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(pricesApi.getPrices).mockResolvedValue(PRICES);
});

describe("Settings → Prices", () => {
  it("shows each model's prices under its own tab, read only without staff", async () => {
    signIn(false);
    renderApp("/settings/prices");
    expect(await screen.findByRole("tab", { name: "Prices", selected: true })).toBeInTheDocument();
    const opus = await screen.findByRole("group", { name: "claude-opus-5-5" });
    expect(within(opus).getByRole("spinbutton", { name: "Cache write 1 h $/MTok" })).toHaveValue(8);
    expect(within(opus).getByRole("spinbutton", { name: "Output $/MTok" })).toBeDisabled();
    expect(within(opus).getByRole("spinbutton", { name: "Context window (tokens)" })).toHaveValue(1_000_000);
    expect(screen.getByRole("spinbutton", { name: "Warn at (% of the window)" })).toHaveValue(70);
    expect(screen.getByTestId("prices-read-only")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save the prices" })).not.toBeInTheDocument();
    await expectNoAxeViolations(screen.getByTestId("prices"));
  });

  it("saves the whole table and K for staff, and shows a refusal", async () => {
    signIn(true);
    const user = userEvent.setup();
    vi.mocked(pricesApi.savePrices).mockRejectedValueOnce(new ApiError(400, "claude-fable-5-2's input must be a number", { error: "claude-fable-5-2's input must be a number" }));
    vi.mocked(pricesApi.savePrices).mockImplementation(async (models, settings) => ({ ...PRICES, models, ...settings }));
    renderApp("/settings/prices");
    const sonnet = await screen.findByRole("group", { name: "claude-sonnet-5-5" });
    await user.click(within(sonnet).getByRole("button", { name: "Remove claude-sonnet-5-5" }));
    await user.click(screen.getByRole("button", { name: "Add a model" }));
    const added = screen.getByRole("group", { name: "A new model" });
    await user.type(within(added).getByRole("textbox", { name: "Model" }), "claude-fable-5-2");
    await user.click(screen.getByRole("button", { name: "Save the prices" }));
    expect(await screen.findByTestId("prices-refused")).toHaveTextContent("must be a number");
    for (const [name, value] of [["Input $/MTok", "8"], ["Cache read $/MTok", "0.2"], ["Cache write 5 min $/MTok", "10"],
      ["Cache write 1 h $/MTok", "16"], ["Output $/MTok", "40"]] as const) {
      await user.type(within(added).getByRole("spinbutton", { name }), value);
    }
    await user.type(within(added).getByRole("spinbutton", { name: "Context window (tokens)" }), "200000");
    await user.type(screen.getByRole("spinbutton", { name: /^K: dollars per 1%/ }), "0.1");
    const warn = screen.getByRole("spinbutton", { name: "Warn at (% of the window)" });
    await user.clear(warn);
    await user.type(warn, "60");
    const resumeShort = screen.getByRole("spinbutton", { name: "Resume up to, a short fix (tokens)" });
    expect(resumeShort).toHaveValue(200_000);
    await user.clear(resumeShort);
    await user.type(resumeShort, "500000");
    await user.click(screen.getByRole("button", { name: "Save the prices" }));
    expect(await screen.findByTestId("prices-saved")).toBeInTheDocument();
    expect(pricesApi.savePrices).toHaveBeenLastCalledWith([
      PRICES.models[0],
      { model: "claude-fable-5-2", input: 8, cache_read: 0.2, cache_write_5m: 10, cache_write_1h: 16, output: 40, context_window: 200_000 },
    ], { window_k_usd: 0.1, resume_short_max_tokens: 500_000, resume_long_max_tokens: 100_000, context_warn_pct: 60, context_high_pct: 85 });
    expect(screen.getByRole("spinbutton", { name: "Resume up to, a long fix (tokens)" })).toHaveValue(100_000);
  });
});
