import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";
import type { AgentSession, AgentSessions } from "../../api/agents";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/agents", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/agents")>()),
  getAgentSessions: vi.fn(),
  createAgentSession: vi.fn(),
  revokeAgentSession: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as api from "../../api/agents";

const signIn = (staff: boolean) =>
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });

const session = (over: Partial<AgentSession> = {}): AgentSession => ({
  id: 1, label: "manager-2", role: "manager", lane: ["JSW-41"], scopes: ["read", "run"], for: "s", name: "manager-2 for s",
  state: "live", created: "2026-11-28T10:00:00Z", expires_at: "2026-11-28T22:00:00Z", renewed_at: null, code_expires_at: "2026-11-28T10:10:00Z",
  exchanged_at: "2026-11-28T10:01:00Z", revoked_at: null, revoked_by: "", ended_how: "", conversation_id: "",
  last_call_at: "2026-11-28T10:05:00Z", last_call: "POST /api/v1/projects/jsw/instances/3/runs/", holds_seat: false, away: null, ...over,
});

const payload = (over: Partial<AgentSessions> = {}): AgentSessions => ({
  sessions: [session(), session({ id: 2, label: "lead-1", role: "lead", lane: [], scopes: ["read", "plan"], name: "lead-1 for s", holds_seat: true,
    expires_at: null, conversation_id: "conv-1" }),
    session({ id: 3, label: "manager-1", name: "manager-1 for s", state: "revoked", revoked_at: "2026-11-28T11:00:00Z", ended_how: "revoked" })],
  default_hours: 12, station_hours: 168, code_minutes: 10, ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.getAgentSessions).mockResolvedValue(payload());
});

describe("Settings → Agents", () => {
  it("lists the sessions with their role, lane, scopes and last call, says which is the lead conversation, and passes axe", async () => {
    signIn(true);
    renderApp("/settings/agents");
    expect(await screen.findByRole("tab", { name: "Agents", selected: true })).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: "Agents" });
    await waitFor(() => expect(within(table).getAllByRole("row")).toHaveLength(4));
    expect(within(table).getAllByText("JSW-41")).toHaveLength(2);  // the two managers' lanes
    expect(within(table).getAllByText("POST /api/v1/projects/jsw/instances/3/runs/")).toHaveLength(3);
    expect(screen.getByTestId("agent-3-state")).toHaveTextContent("Revoked");
    expect(screen.queryByTestId("agent-3-revoke")).not.toBeInTheDocument();
    // The lead conversation (JSW-55) is listed with the rest: no expiry, and no seat to take back here.
    expect(within(table).getByText("lead-1 for s · the lead conversation")).toBeInTheDocument();
    expect(within(table).getByText("no expiry: until a handover or a revoke")).toBeInTheDocument();
    expect(screen.queryByTestId("agents-seat")).not.toBeInTheDocument();
    await expectNoAxeViolations(screen.getByTestId("agents-tab"));
  });

  it("is staff only", async () => {
    signIn(false);
    renderApp("/settings/agents");
    expect(await screen.findByTestId("agents-staff-only")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("creates a manager's session with its lane and shows its start code once", async () => {
    signIn(true);
    vi.mocked(api.createAgentSession).mockResolvedValue({ session: session({ state: "waiting" }), code: "the-start-code" });
    renderApp("/settings/agents");
    await userEvent.click(await screen.findByTestId("agents-new"));
    expect(screen.getByTestId("agents-form-scope-plan")).toBeDisabled();  // a manager can't plan
    // A lead is made in Settings → Lead (JSW-55), never here.
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("combobox", { name: "Role" }));
    expect((await screen.findAllByRole("option")).map((o) => o.textContent)).toEqual(["Manager", "Station (a hub's read)"]);
    await userEvent.click(screen.getByRole("option", { name: "Manager" }));
    await userEvent.type(screen.getByTestId("agents-form-lane"), "JSW-41, JSW-42");
    await userEvent.type(screen.getByTestId("agents-form-label"), "manager-2");
    await userEvent.click(screen.getByRole("button", { name: "Create the start code" }));
    expect(api.createAgentSession).toHaveBeenCalledWith({
      role: "manager", label: "manager-2", lane: ["JSW-41", "JSW-42"], scopes: ["read", "run", "answer"], expires_hours: 12 });
    expect(await screen.findByTestId("agents-code")).toHaveTextContent("manager-2 for s");
    expect(screen.getByDisplayValue("the-start-code")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("agents-code-done"));
    expect(screen.queryByDisplayValue("the-start-code")).not.toBeInTheDocument();
  });

  it("creates a station session (JSW-45): read only (JSW-100), no lane", async () => {
    signIn(true);
    vi.mocked(api.createAgentSession).mockResolvedValue({
      session: session({ label: "station-1", role: "station", lane: [], scopes: ["read"], name: "station-1 for s", state: "waiting" }),
      code: "the-station-code" });
    const user = userEvent.setup();
    renderApp("/settings/agents");
    await user.click(await screen.findByTestId("agents-new"));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("combobox", { name: "Role" }));
    await user.click(await screen.findByRole("option", { name: "Station (a hub's read)" }));
    expect(screen.queryByTestId("agents-form-lane")).not.toBeInTheDocument();
    for (const scope of ["run", "answer", "sync", "command", "plan", "merge", "backlog"]) expect(screen.getByTestId(`agents-form-scope-${scope}`)).toBeDisabled();
    expect(screen.getByTestId("agents-form-scope-read")).toBeChecked();
    expect(screen.getByTestId("agents-form-scope-sync")).not.toBeChecked();
    await user.click(within(dialog).getByRole("button", { name: "Create the start code" }));
    expect(api.createAgentSession).toHaveBeenCalledWith({ role: "station", label: undefined, lane: [], scopes: ["read"], expires_hours: 168 });
    expect(await screen.findByTestId("agents-code")).toHaveTextContent("station-1 for s");
  });

  it("revokes a session", async () => {
    signIn(true);
    vi.mocked(api.revokeAgentSession).mockResolvedValue({ session: session({ state: "revoked" }) });
    renderApp("/settings/agents");
    await userEvent.click(await screen.findByRole("button", { name: "Revoke manager-2" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Revoke" }));
    expect(api.revokeAgentSession).toHaveBeenCalledWith(1);
    expect(await screen.findByTestId("agents-revoked")).toHaveTextContent("manager-2 revoked.");
  });
});
