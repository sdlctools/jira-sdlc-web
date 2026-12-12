import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import { expectNoAxeViolations } from "../../test/axe";
import { PROFILES, TEAMS, TEAMS_NO_DEFAULT, team } from "../../test/profiles";
import { renderApp } from "../../test/renderApp";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/profiles", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/profiles")>()),
  getProfiles: vi.fn(),
}));
vi.mock("../../api/teams", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/teams")>()),
  getTeams: vi.fn(),
  createTeam: vi.fn(),
  updateTeam: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as profilesApi from "../../api/profiles";
import * as teamsApi from "../../api/teams";

const signIn = (staff: boolean) =>
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(profilesApi.getProfiles).mockResolvedValue({ profiles: PROFILES });
  vi.mocked(teamsApi.getTeams).mockResolvedValue(TEAMS);
});

describe("Settings → Teams (JSW-61)", () => {
  it("lists the station's teams with their roles, the default marked and the built-in default, read only without staff", async () => {
    signIn(false);
    renderApp("/settings/teams");
    expect(await screen.findByRole("tab", { name: "Teams", selected: true })).toBeInTheDocument();
    const acme = await screen.findByRole("region", { name: "acme" });
    // Each team is a table with a seat per role: a filled seat its profile's avatar and name, an empty one dashed.
    const table = within(acme).getByRole("group", { name: "acme's seats: a seat per role" });
    expect(within(table).getByTestId("team-acme-table-badge")).toHaveTextContent("Default");
    expect(within(table).getAllByRole("listitem")).toHaveLength(5);
    expect(screen.getByTestId("team-acme-table-seat-executor-name")).toHaveTextContent("opus-high");
    expect(screen.getByTestId("team-acme-table-seat-executor-avatar")).toHaveTextContent("Op");
    expect(screen.getByTestId("team-acme-table-seat-reviewer-avatar")).toHaveTextContent("So");
    expect(screen.getByTestId("team-acme-table-seat-qa-avatar")).toHaveAttribute("data-filled", "false");
    expect(screen.getByTestId("team-acme-table-seat-qa-empty")).toHaveTextContent("built-in default");
    expect(screen.getByTestId("team-acme-table-seat-qa-role")).toHaveTextContent("QA");
    expect(within(acme).queryByRole("button", { name: /Choose its profile/ })).toBeNull(); // read only
    const beta = screen.getByRole("region", { name: "beta" });
    expect(within(beta).queryByTestId("team-beta-table-badge")).toBeNull();
    expect(screen.getByTestId("team-beta-table-seat-assigner-name")).toHaveTextContent("fable-medium");
    expect(screen.getByTestId("team-beta-table-seat-assigner-avatar")).toHaveTextContent("Fa");
    expect(screen.getByTestId("team-beta-table-seat-executor-avatar")).toHaveAttribute("data-filled", "false");
    const builtin = screen.getByTestId("teams-builtin-roles");
    expect(within(builtin).getByTestId("teams-builtin-roles-assigner")).toHaveTextContent("opus, high");
    expect(within(builtin).getByTestId("teams-builtin-roles-reviewer")).toHaveTextContent("sonnet, high");
    expect(within(builtin).getByTestId("teams-builtin-roles-qa")).toHaveTextContent("sonnet");
    expect(screen.getByTestId("teams-station")).toHaveTextContent("Station: hub");
    expect(screen.getByTestId("teams-read-only")).toBeInTheDocument();
    expect(screen.queryByTestId("teams-no-default")).toBeNull();
    expect(screen.queryByRole("button", { name: "New team…" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Rename acme" })).toBeNull();
    await expectNoAxeViolations(screen.getByTestId("teams-tab"));
  });

  it("invites staff to pick a default when the station has none, and makes one the default", async () => {
    signIn(true);
    vi.mocked(teamsApi.getTeams).mockResolvedValue(TEAMS_NO_DEFAULT);
    vi.mocked(teamsApi.updateTeam).mockResolvedValue({ ...TEAMS.teams[1], default: true });
    renderApp("/settings/teams");
    expect(await screen.findByTestId("teams-no-default")).toHaveTextContent("Pick one of the teams below as this station's default.");
    // The cards sit in a grid (two columns on wide screens); the notice stays above it, full width.
    const grid = screen.getByTestId("teams-grid");
    expect(within(grid).getAllByRole("region")).toHaveLength(2);
    expect(within(grid).queryByTestId("teams-no-default")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Make beta this station's default" }));
    expect(teamsApi.updateTeam).toHaveBeenCalledWith(8, { default: true });
    expect(await screen.findByTestId("teams-default-saved")).toHaveTextContent("beta is this station's default team.");
    await waitFor(() => expect(teamsApi.getTeams).toHaveBeenCalledTimes(2)); // read again
  });

  it("clears the default", async () => {
    signIn(true);
    vi.mocked(teamsApi.updateTeam).mockResolvedValue({ ...TEAMS.teams[0], default: false });
    renderApp("/settings/teams");
    await userEvent.click(await screen.findByRole("button", { name: "Clear acme as this station's default" }));
    expect(teamsApi.updateTeam).toHaveBeenCalledWith(7, { default: false });
    expect(await screen.findByTestId("teams-default-saved")).toHaveTextContent("This station has no default team now");
  });

  it("creates a team for staff, and shows the refusals at their fields", async () => {
    signIn(true);
    vi.mocked(teamsApi.createTeam)
      .mockRejectedValueOnce(new ApiError(400, "name: another team has this name", { error: "name: another team has this name", fields: { name: "another team has this name" } }))
      .mockRejectedValueOnce(new ApiError(400, "roles", { error: "a retired profile can't be in a team", fields: { roles: "haiku-old is retired" } }))
      .mockResolvedValueOnce(team({ id: 12, name: "gamma" }));
    renderApp("/settings/teams");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "New team…" }));
    const dialog = await screen.findByRole("dialog", { name: "New team" });
    const submit = within(dialog).getByRole("button", { name: "Create the team" });
    expect(submit).toBeDisabled(); // a name first
    // The station has a default: a new team doesn't take it unless asked.
    expect(within(dialog).getByRole("checkbox", { name: "Make it this station's default" })).not.toBeChecked();
    await user.type(within(dialog).getByRole("textbox", { name: "Name" }), "acme");
    await user.click(within(dialog).getByRole("combobox", { name: "Executor" }));
    expect(screen.queryByRole("option", { name: /haiku-old/ })).toBeNull(); // retired
    await user.click(await screen.findByRole("option", { name: "fable-high · claude-fable-5-2, high" }));
    await user.click(submit);
    expect(await within(dialog).findByText("another team has this name")).toBeInTheDocument();
    await user.clear(within(dialog).getByRole("textbox", { name: "Name" }));
    await user.type(within(dialog).getByRole("textbox", { name: "Name" }), "gamma");
    await user.click(submit);
    expect(await within(dialog).findByTestId("team-form-roles-refused")).toHaveTextContent("haiku-old is retired");
    await user.click(within(dialog).getByRole("checkbox", { name: "Make it this station's default" }));
    await user.click(submit);
    expect(teamsApi.createTeam).toHaveBeenLastCalledWith({
      name: "gamma", roles: { assigner: null, executor: 4, reviewer: null, qa: null, manager: null }, default: true,
    });
    expect(await screen.findByTestId("teams-saved")).toHaveTextContent("gamma is created.");
    await waitFor(() => expect(teamsApi.getTeams).toHaveBeenCalledTimes(2));
  });

  it("renames a team, and saves only the roles changed", async () => {
    signIn(true);
    vi.mocked(teamsApi.updateTeam).mockImplementation(async (id, fields) => ({ ...TEAMS.teams.find((one) => one.id === id)!, ...(fields.name && { name: fields.name }) }));
    renderApp("/settings/teams");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Rename beta" }));
    const dialog = await screen.findByRole("dialog", { name: "Rename beta" });
    const name = within(dialog).getByRole("textbox", { name: "Name" });
    await user.clear(name);
    await user.type(name, "beta-2");
    await user.click(within(dialog).getByRole("button", { name: "Rename" }));
    expect(teamsApi.updateTeam).toHaveBeenLastCalledWith(8, { name: "beta-2" });
    expect(await screen.findByText("beta-2 is saved.")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    const acme = await screen.findByRole("region", { name: "acme" });
    const save = within(acme).getByRole("button", { name: "Save the roles" });
    expect(save).toBeDisabled();
    const reviewer = within(acme).getByRole("button", { name: "Reviewer: sonnet-high. Choose its profile" });
    await user.click(reviewer);
    expect(reviewer).toHaveAttribute("aria-expanded", "true");
    const menu = await screen.findByRole("menu");
    expect(within(menu).getByRole("menuitem", { name: "sonnet-high · claude-sonnet-5-5, high" })).toHaveClass("Mui-selected");
    expect(within(menu).queryByRole("menuitem", { name: /haiku-old/ })).toBeNull(); // retired: not a choice
    await user.click(within(menu).getByRole("menuitem", { name: "Built-in (sonnet, high)" }));
    expect(screen.getByTestId("team-acme-table-seat-reviewer-avatar")).toHaveAttribute("data-filled", "false");
    await user.click(save);
    expect(teamsApi.updateTeam).toHaveBeenLastCalledWith(7, { roles: { reviewer: null } });
    expect(await screen.findByText("acme is saved.")).toBeInTheDocument();
  });

  it("fills an empty seat from the keyboard: focus the seat, Enter, pick a profile", async () => {
    signIn(true);
    vi.mocked(teamsApi.updateTeam).mockResolvedValue(TEAMS.teams[1]);
    renderApp("/settings/teams");
    const user = userEvent.setup();
    const beta = await screen.findByRole("region", { name: "beta" });
    const executor = within(beta).getByRole("button", { name: "Executor: built-in default (opus, high). Choose its profile" });
    executor.focus();
    await user.keyboard("{Enter}");
    const menu = await screen.findByRole("menu");
    expect(within(menu).getByRole("menuitem", { name: "Built-in (opus, high)" })).toHaveClass("Mui-selected");
    await user.keyboard("{ArrowDown}{ArrowDown}{Enter}"); // past the built-in, to the second profile: fable-medium
    await waitFor(() => expect(screen.queryByRole("menu")).toBeNull());
    expect(screen.getByTestId("team-beta-table-seat-executor-name")).toHaveTextContent("fable-medium");
    expect(screen.getByTestId("team-beta-table-seat-executor-avatar")).toHaveTextContent("Fa");
    await user.click(within(beta).getByRole("button", { name: "Save the roles" }));
    expect(teamsApi.updateTeam).toHaveBeenLastCalledWith(8, { roles: { executor: 3 } });
    await expectNoAxeViolations(beta);
  });
});
