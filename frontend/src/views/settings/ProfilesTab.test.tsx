import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import { expectNoAxeViolations } from "../../test/axe";
import { pasteInto } from "../../test/pasteInto";
import { PROFILES, profile } from "../../test/profiles";
import { renderApp } from "../../test/renderApp";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/profiles", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/profiles")>()),
  getProfiles: vi.fn(),
  createProfile: vi.fn(),
  updateProfile: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as profilesApi from "../../api/profiles";

const signIn = (staff: boolean) =>
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(profilesApi.getProfiles).mockResolvedValue({ profiles: PROFILES });
});

describe("Settings → Worker profiles", () => {
  it("lists the workspace's profiles under its own tab, read only without staff", async () => {
    signIn(false);
    renderApp("/settings/profiles");
    expect(await screen.findByRole("tab", { name: "Worker profiles", selected: true })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Appearance" })).toHaveAttribute("href", "/settings/appearance");
    const table = await screen.findByRole("table", { name: "Worker profiles" });
    await waitFor(() => expect(within(table).getAllByRole("row")).toHaveLength(PROFILES.length + 1));
    expect(within(table).getByText("claude-sonnet-5-5")).toBeInTheDocument();
    expect(screen.getByTestId("profile-haiku-old-state")).toHaveTextContent("Retired");
    expect(within(table).getByText("The CLI's default")).toBeInTheDocument(); // haiku-old has no effort
    expect(screen.getByTestId("profiles-read-only")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New profile…" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retire opus-high" })).not.toBeInTheDocument();
    await expectNoAxeViolations(screen.getByTestId("profiles-tab"));
  });

  it("creates a profile for staff, and shows a refusal by its field", async () => {
    signIn(true);
    vi.mocked(profilesApi.createProfile)
      .mockRejectedValueOnce(new ApiError(400, "name: another profile has this name", { error: "name: another profile has this name", fields: { name: "another profile has this name" } }))
      .mockResolvedValueOnce(profile({ id: 12, name: "haiku-low", model: "claude-haiku-5-5", effort: "low" }));
    renderApp("/settings/profiles");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "New profile…" }));
    const dialog = await screen.findByRole("dialog", { name: "New worker profile" });
    const submit = within(dialog).getByRole("button", { name: "Save the profile" });
    expect(submit).toBeDisabled(); // a name and a model first
    await pasteInto(within(dialog).getByRole("textbox", { name: "Name" }), "opus-high");
    await pasteInto(within(dialog).getByRole("textbox", { name: "Model" }), "claude-haiku-5-5");
    await user.click(within(dialog).getByRole("combobox", { name: "Effort" }));
    await user.click(await screen.findByRole("option", { name: "low" }));
    await user.click(submit);
    expect(await within(dialog).findByText("another profile has this name")).toBeInTheDocument();
    await user.clear(within(dialog).getByRole("textbox", { name: "Name" }));
    await pasteInto(within(dialog).getByRole("textbox", { name: "Name" }), "haiku-low");
    await user.click(submit);
    expect(profilesApi.createProfile).toHaveBeenLastCalledWith({ name: "haiku-low", model: "claude-haiku-5-5", effort: "low", note: "" });
    expect(await screen.findByTestId("profiles-saved")).toHaveTextContent("haiku-low is saved.");
    expect(profilesApi.getProfiles).toHaveBeenCalledTimes(2); // read again
  });

  it("edits a profile, and retires and brings one back", async () => {
    signIn(true);
    vi.mocked(profilesApi.updateProfile).mockImplementation(async (id, fields) => ({ ...PROFILES.find((p) => p.id === id)!, ...fields }));
    renderApp("/settings/profiles");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Edit opus-high" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit opus-high" });
    expect(within(dialog).getByText(/keep the model and effort they ran with/)).toBeInTheDocument();
    const note = within(dialog).getByRole("textbox", { name: "Note (optional)" });
    await user.type(note, "for large refactors");
    await user.click(within(dialog).getByRole("button", { name: "Save the profile" }));
    expect(profilesApi.updateProfile).toHaveBeenCalledWith(1, { name: "opus-high", model: "claude-opus-5-5", effort: "high", note: "for large refactors" });

    await user.click(await screen.findByRole("button", { name: "Retire sonnet-high" }));
    expect(profilesApi.updateProfile).toHaveBeenLastCalledWith(2, { retired: true });
    expect(await screen.findByTestId("profiles-retired")).toHaveTextContent("sonnet-high is retired");
    await user.click(await screen.findByRole("button", { name: "Bring back haiku-old" }));
    expect(profilesApi.updateProfile).toHaveBeenLastCalledWith(9, { retired: false });
  });
});
