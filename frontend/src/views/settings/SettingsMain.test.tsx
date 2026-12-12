import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, within } from "@testing-library/react";

import { renderApp } from "../../test/renderApp";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/credentialProfiles", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/credentialProfiles")>()),
  getCredentialProfiles: vi.fn(),
}));
vi.mock("../../api/prices", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/prices")>()),
  getPrices: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as credentialsApi from "../../api/credentialProfiles";
import * as pricesApi from "../../api/prices";

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: true, username: "s", is_staff: true, instance: null, station: "pc1", main_url: "" });
  vi.mocked(credentialsApi.getCredentialProfiles).mockResolvedValue({ folder: "", default: "", read_only: "", profiles: [] });
  vi.mocked(pricesApi.getPrices).mockResolvedValue({
    models: [], window_k_usd: null, resume_short_max_tokens: 200_000, resume_long_max_tokens: 100_000,
    resume_defaults: { short: 200_000, long: 100_000 }, window_updated_by: "", window_updated: null,
    context_warn_pct: 70, context_high_pct: 85, context_defaults: { warn: 70, high: 85 },
  });
});

/** JSW-37 added Credential profiles, JSW-38 Prices, JSW-41 Agents, JSW-55 Lead, JSW-45 Stations, JSW-51 QA and JSW-61 Teams to the same tab list:
 * none may drop another. */
describe("Settings tabs", () => {
  it("lists every tab, credential profiles, prices and agents, in order", async () => {
    renderApp("/settings/appearance");
    const tabs = within(await screen.findByTestId("settings-tabs")).getAllByRole("tab");
    expect(tabs.map((tab) => tab.textContent)).toEqual(["Appearance", "Worker profiles", "Teams", "Credential profiles", "Prices", "Agents", "Lead", "Stations", "QA"]);
  });

  it.each([
    ["/settings/credentials", "Credential profiles"],
    ["/settings/prices", "Prices"],
  ])("%s selects its own tab", async (path, name) => {
    renderApp(path);
    expect(await screen.findByRole("tab", { name, selected: true })).toBeInTheDocument();
  });
});
