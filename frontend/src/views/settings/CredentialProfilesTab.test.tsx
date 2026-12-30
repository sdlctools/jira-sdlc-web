import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "../../test/axe";
import { pasteInto } from "../../test/pasteInto";
import { renderApp } from "../../test/renderApp";
import { CREDENTIAL_KEYS, type CredentialProfile } from "../../api/credentialProfiles";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/credentialProfiles", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/credentialProfiles")>()),
  getCredentialProfiles: vi.fn(),
  createCredentialProfile: vi.fn(),
  updateCredentialProfile: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as api from "../../api/credentialProfiles";

const signIn = (staff: boolean) =>
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });

const profile = (over: Partial<CredentialProfile> = {}): CredentialProfile => ({
  name: "acme", path: "~/.config/jira-sdlc/profiles/acme.env", mode: "0600", private: true, owners: ["acme"],
  keys: CREDENTIAL_KEYS.map((key) => ({ key, state: "set", secret: key.endsWith("TOKEN") })),
  complete: true, default: true, projects: [{ slug: "demo", name: "Demo", seen: "check" }], ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.getCredentialProfiles).mockResolvedValue({
    folder: "~/.config/jira-sdlc/profiles", default: "acme", read_only: "",
    profiles: [profile(), profile({ name: "loose", mode: "0644", private: false, default: false, projects: [] })],
  });
});

describe("Settings → Credential profiles", () => {
  it("lists the profiles, their owners and users, never a value, and passes axe", async () => {
    signIn(true);
    renderApp("/settings/credentials");
    expect(await screen.findByRole("tab", { name: "Credential profiles", selected: true })).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: "Credential profiles" });
    await waitFor(() => expect(within(table).getAllByRole("row")).toHaveLength(3));
    expect(within(table).getByText("demo")).toBeInTheDocument();
    expect(screen.getByTestId("credential-profile-acme-keys")).toHaveTextContent("7 of 7 keys set");
    expect(screen.getByTestId("credential-profile-loose-keys")).toHaveTextContent("Open to others (0644): refused");
    await expectNoAxeViolations(screen.getByTestId("credential-profiles-tab"));
  });

  it("is staff only", async () => {
    signIn(false);
    renderApp("/settings/credentials");
    expect(await screen.findByTestId("credential-profiles-staff-only")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("creates a profile with all seven keys and its owners", async () => {
    signIn(true);
    vi.mocked(api.createCredentialProfile).mockResolvedValue({ ...profile({ name: "globex" }), checks_queued: [] });
    renderApp("/settings/credentials");
    await userEvent.click(await screen.findByTestId("credential-profiles-new"));
    // The name is typed: a field nobody can type into must fail here ("replaces one key" types into a key's).
    await userEvent.type(screen.getByTestId("credential-profile-form-name"), "globex");
    const submit = screen.getByRole("button", { name: "Write it" });
    expect(submit).toBeDisabled();
    for (const key of ["PROFILE_GITHUB_OWNERS", ...CREDENTIAL_KEYS]) await pasteInto(screen.getByTestId(`credential-profile-form-${key}`), `v-${key}`);
    expect(screen.getByTestId("credential-profile-form-GITHUB_PAT_TOKEN")).toHaveAttribute("type", "password");
    await userEvent.click(submit);
    expect(api.createCredentialProfile).toHaveBeenCalledWith("globex", expect.objectContaining({ PROFILE_GITHUB_OWNERS: "v-PROFILE_GITHUB_OWNERS", GITHUB_PAT_TOKEN: "v-GITHUB_PAT_TOKEN" }));
    expect(await screen.findByTestId("credential-profiles-saved")).toBeInTheDocument();
  });

  it("replaces one key, and says the users' checks run again", async () => {
    signIn(true);
    vi.mocked(api.updateCredentialProfile).mockResolvedValue({ ...profile(), checks_queued: ["demo"] });
    renderApp("/settings/credentials");
    await userEvent.click(await screen.findByRole("button", { name: "Replace a key of acme" }));
    await userEvent.type(screen.getByTestId("credential-profile-form-GITHUB_PAT_TOKEN"), "new-pat");
    await userEvent.click(screen.getByRole("button", { name: "Write it" }));
    expect(api.updateCredentialProfile).toHaveBeenCalledWith("acme", { GITHUB_PAT_TOKEN: "new-pat" });
    expect(await screen.findByTestId("credential-profiles-saved")).toHaveTextContent("checks queued for 1 project(s)");
  });
});
