import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import type { QaSetting } from "../../api/types";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/qa", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/qa")>()),
  getQaSetting: vi.fn(),
  setQaSetting: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as qaApi from "../../api/qa";

const signIn = (staff: boolean) =>
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });

const SETTING: QaSetting = { enabled: false, station: "hub", updated_by: "", updated: null };

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(qaApi.getQaSetting).mockResolvedValue(SETTING);
});

describe("Settings → QA (JSW-51)", () => {
  it("shows this station's QA setting under its own tab, off by default, read only without staff", async () => {
    signIn(false);
    renderApp("/settings/qa");
    expect(await screen.findByRole("tab", { name: "QA", selected: true })).toBeInTheDocument();
    const form = await screen.findByTestId("qa-setting");
    expect(within(form).getByText("Station: hub")).toBeInTheDocument();
    const toggle = within(form).getByRole("switch", { name: "This station runs QA" });
    expect(toggle).not.toBeChecked();
    expect(toggle).toBeDisabled();
    expect(within(form).getByText(/Chrome with Claude in Chrome signed in, on this machine. One QA run at a time./)).toBeInTheDocument();
    // Its runs' profile is their team's (JSW-61): no picker here, a link to the teams.
    expect(within(form).queryByRole("combobox")).toBeNull();
    expect(within(form).getByRole("link", { name: "Teams" })).toHaveAttribute("href", "/settings/teams");
    expect(within(form).queryByRole("button", { name: "Save" })).toBeNull();
    expect(within(form).getByTestId("qa-setting-sign-in-hint")).toBeInTheDocument();
    await expectNoAxeViolations(form);
  });

  it("turns QA on for staff, and shows a refusal", async () => {
    signIn(true);
    vi.mocked(qaApi.setQaSetting).mockRejectedValueOnce(new ApiError(400, "no such profile", { error: "no such profile: 77" }));
    vi.mocked(qaApi.setQaSetting).mockImplementation(async (fields) => ({ ...SETTING, enabled: fields.enabled ?? false, updated_by: "s", updated: "2026-11-29T09:00:00Z" }));
    renderApp("/settings/qa");
    const form = await screen.findByTestId("qa-setting");
    const save = within(form).getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    await userEvent.click(within(form).getByRole("switch", { name: "This station runs QA" }));
    await userEvent.click(save);
    expect(qaApi.setQaSetting).toHaveBeenLastCalledWith({ enabled: true });
    expect(await within(form).findByTestId("qa-setting-refused")).toHaveTextContent("no such profile: 77");
    await userEvent.click(save);
    expect(await screen.findByText("QA setting saved.")).toBeInTheDocument();
    expect(within(form).getByRole("switch", { name: "This station runs QA" })).toBeChecked();
    expect(within(form).getByTestId("qa-setting-updated")).toHaveTextContent("Changed by s,");
  });
});
