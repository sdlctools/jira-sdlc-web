import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";
import type { AwayGrant } from "../../api/agents";
import type { LeadConversation, LeadView } from "../../api/lead";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/agents", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/agents")>()),
  revokeAgentSession: vi.fn(),
}));
vi.mock("../../api/lead", () => ({ getLeadView: vi.fn(), createLeadConversation: vi.fn(), setAway: vi.fn() }));
import * as authApi from "../../api/auth";
import * as agentsApi from "../../api/agents";
import * as api from "../../api/lead";

const signIn = (staff: boolean) =>
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, own: null });

const BOXES = ["merge", "done", "wipe", "approve", "answer", "permission"];
const away = (over: Partial<AwayGrant> = {}): AwayGrant => ({
  on: false, until: null, ended: false, boxes: Object.fromEntries(BOXES.map((b) => [b, false])), in_force: [], set_by: "", set_at: null, ...over,
});

const lead = (over: Partial<LeadConversation> = {}): LeadConversation => ({
  id: 5, label: "lead-2", role: "lead", lane: [], scopes: ["read", "run", "answer", "sync", "command", "plan", "merge"], for: "s",
  name: "lead-2 for s", state: "live", created: "2026-11-29T10:00:00Z", expires_at: null, code_expires_at: "2026-11-29T10:10:00Z",
  exchanged_at: "2026-11-29T10:01:00Z", revoked_at: null, revoked_by: "", ended_how: "", conversation_id: "c0ffee00-0000-4000-8000-000000000002",
  last_call_at: "2026-11-29T10:05:00Z", last_call: "GET /api/v1/agent/me/", holds_seat: true, away: away(),
  previous: { id: 4, label: "lead-1" }, next: null, conversation: { id: 77, project: "jsw", cost_usd: 13.5 }, ...over,
});

const past = lead({
  id: 4, label: "lead-1", name: "lead-1 for s", state: "handed_over", revoked_at: "2026-11-29T10:01:00Z", revoked_by: "handover to lead-2",
  ended_how: "handover", conversation_id: "c0ffee00-0000-4000-8000-000000000001", holds_seat: false, previous: null,
  next: { id: 5, label: "lead-2" }, conversation: null, exchanged_at: "2026-11-28T09:00:00Z",
});

const view = (over: Partial<LeadView> = {}): LeadView => ({
  lead: lead(), waiting: [], past: [past],
  boxes: [
    ...BOXES.map((box) => ({ box, name: box, what: box, risky: box === "permission", available: true })),
    { box: "land-story", name: "Land a story", what: "land a story into development (when stories exist)", risky: false, available: false },
  ],
  code_minutes: 10, command: 'claude "/jira-sdlc:lead {code}"', ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.getLeadView).mockResolvedValue(view());
});

describe("Settings → Lead", () => {
  it("shows the live lead with its conversation, the past ones with how they ended, and passes axe", async () => {
    signIn(true);
    renderApp("/settings/lead");
    expect(await screen.findByRole("tab", { name: "Lead", selected: true })).toBeInTheDocument();
    expect(await screen.findByTestId("lead-live-name")).toHaveTextContent("lead-2 for s");
    expect(screen.getByTestId("lead-live-conversation-id")).toHaveTextContent("c0ffee00-0000-4000-8000-000000000002");
    expect(screen.getByTestId("lead-live-conversation-link")).toHaveAttribute("href", "/projects/jsw/conversations/77");
    expect(screen.getByTestId("lead-live-conversation-cost")).toHaveTextContent("$13.50");
    expect(screen.getByTestId("lead-live-previous")).toHaveTextContent("lead-1");
    const table = screen.getByRole("table", { name: "Past lead conversations" });
    await waitFor(() => expect(within(table).getAllByRole("row")).toHaveLength(2));
    expect(within(table).getByText("Handed over to lead-2")).toBeInTheDocument();
    expect(within(table).getByText("after — · before lead-2")).toBeInTheDocument();
    expect(screen.getByTestId("lead-past-4-conversation")).toHaveTextContent("Not synced yet");  // null, never $0
    await expectNoAxeViolations(screen.getByTestId("lead-tab"));
  });

  it("says why a lead has no lead before it: none was live when it started (after a revoke, or the first)", async () => {
    signIn(true);
    vi.mocked(api.getLeadView).mockResolvedValue(view({ lead: lead({ previous: null }),
      past: [lead({ ...past, state: "revoked", ended_how: "revoked", revoked_by: "s", next: null })] }));
    renderApp("/settings/lead");
    expect(await screen.findByTestId("lead-live-previous")).toHaveTextContent("Nobody: no lead was live when it started (it is the first, or the one before it was revoked).");
    const table = screen.getByRole("table", { name: "Past lead conversations" });
    expect(await within(table).findByText("Revoked by s")).toBeInTheDocument();
    expect(within(table).getByText("after — · before —")).toBeInTheDocument();
    expect(screen.getByTestId("lead-past")).toHaveTextContent("a lead that was revoked has no lead after it, and the next one made has none before it");
  });

  it("is staff only", async () => {
    signIn(false);
    renderApp("/settings/lead");
    expect(await screen.findByTestId("lead-staff-only")).toBeInTheDocument();
    expect(screen.queryByTestId("lead-new")).not.toBeInTheDocument();
  });

  it("makes a new lead conversation and shows the line to run once, saying it is the handover", async () => {
    signIn(true);
    vi.mocked(api.createLeadConversation).mockResolvedValue({
      session: lead({ id: 6, label: "lead-3", name: "lead-3 for s", state: "waiting", holds_seat: false }),
      code: "the-code", command: 'claude "/jira-sdlc:lead the-code"' });
    renderApp("/settings/lead");
    await userEvent.click(await screen.findByTestId("lead-new"));
    const shown = await screen.findByTestId("lead-code");
    expect(shown).toHaveTextContent("Start lead-3 for s");
    expect(screen.getByDisplayValue('claude "/jira-sdlc:lead the-code"')).toBeInTheDocument();
    expect(shown).toHaveTextContent("lead-2 ends: that is the handover");
    expect(shown).toHaveTextContent("If you never run it, lead-2 stays the lead.");
    await userEvent.click(screen.getByTestId("lead-code-done"));
    expect(screen.queryByDisplayValue('claude "/jira-sdlc:lead the-code"')).not.toBeInTheDocument();
  });

  it("says so when no lead is live, and away mode has nobody to grant", async () => {
    signIn(true);
    vi.mocked(api.getLeadView).mockResolvedValue(view({ lead: null, past: [], waiting: [lead({ id: 6, label: "lead-3", state: "waiting", holds_seat: false })] }));
    renderApp("/settings/lead");
    expect(await screen.findByTestId("lead-none")).toHaveTextContent("you plan alone");
    expect(screen.getByTestId("lead-waiting-6")).toHaveTextContent("lead-3: its code isn't used yet");
    expect(screen.getByTestId("lead-away-status")).toHaveTextContent("there is none");
    expect(screen.getByTestId("lead-away-on")).toBeDisabled();
    expect(screen.getByTestId("lead-away-box-merge")).toBeDisabled();
    expect(screen.getByTestId("lead-away-save")).toBeDisabled();
    expect(screen.getByText("No past lead conversation yet.")).toBeInTheDocument();
  });

  it("switches away mode on with its boxes and an end, every box unticked at first", async () => {
    signIn(true);
    const until = "2030-01-02T03:04";
    const saved = view({ lead: lead({ away: away({ on: true, until: new Date(until).toISOString(), boxes: { ...away().boxes, merge: true, permission: true },
      in_force: ["merge", "permission"], set_by: "s", set_at: "2026-11-29T10:06:00Z" }) }) });
    vi.mocked(api.setAway).mockResolvedValue(saved);
    const user = userEvent.setup();
    renderApp("/settings/lead");
    expect(await screen.findByTestId("lead-away-status")).toHaveTextContent("Off: the lead asks you.");
    for (const box of BOXES) expect(screen.getByTestId(`lead-away-box-${box}`)).not.toBeChecked();
    // Designed, with nothing to grant yet: shown, never tickable.
    expect(screen.getByTestId("lead-away-box-land-story")).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: "Answer permission cards" })).toHaveAccessibleDescription(/The riskiest/);
    expect(screen.getByTestId("lead-away-until")).toBeDisabled();  // an end only while it is on
    expect(screen.getByTestId("lead-away-save")).toBeDisabled();
    await user.click(screen.getByRole("switch", { name: "Away mode" }));
    await user.click(screen.getByRole("checkbox", { name: "Merge an issue's PR by policy" }));
    await user.click(screen.getByRole("checkbox", { name: "Answer permission cards" }));
    await user.type(screen.getByTestId("lead-away-until"), until);
    await user.click(screen.getByRole("button", { name: "Save away mode" }));
    expect(api.setAway).toHaveBeenCalledWith({ on: true, boxes: ["merge", "permission"], until: new Date(until).toISOString() });
    expect(await screen.findByTestId("lead-away-saved")).toHaveTextContent("Away mode is on.");
    await waitFor(() => expect(screen.getByTestId("lead-away-status")).toHaveTextContent(/^On until .* Set by s,/));
    expect(screen.getByTestId("lead-away-box-merge")).toBeChecked();
    expect(screen.getByTestId("lead-away-save")).toBeDisabled();
  });

  it("shows an away mode that ended by itself, and a refusal as the app said it", async () => {
    signIn(true);
    vi.mocked(api.getLeadView).mockResolvedValue(view({ lead: lead({ away: away({ until: "2026-11-29T09:00:00Z", ended: true,
      boxes: { ...away().boxes, merge: true }, set_by: "s", set_at: "2026-11-29T08:00:00Z" }) }) }));
    vi.mocked(api.setAway).mockRejectedValue(Object.assign(new Error("until is in the past"), { status: 400, body: { error: "until is in the past" } }));
    const user = userEvent.setup();
    renderApp("/settings/lead");
    expect(await screen.findByTestId("lead-away-status")).toHaveTextContent("Ended by itself at");
    expect(screen.getByTestId("lead-away-box-merge")).toBeChecked();  // kept for the next time, inert now
    await user.click(screen.getByRole("switch", { name: "Away mode" }));
    await user.click(screen.getByRole("button", { name: "Save away mode" }));
    expect(api.setAway).toHaveBeenCalledWith({ on: true, boxes: ["merge"], until: null });
    expect(await screen.findByTestId("lead-away-refused")).toHaveTextContent("until is in the past");
  });

  it("revokes the lead conversation", async () => {
    signIn(true);
    vi.mocked(agentsApi.revokeAgentSession).mockResolvedValue({ session: lead({ state: "revoked", ended_how: "revoked" }) });
    renderApp("/settings/lead");
    await userEvent.click(await screen.findByTestId("lead-live-revoke"));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("you plan alone until you make a new lead conversation");
    await userEvent.click(within(dialog).getByRole("button", { name: "Revoke" }));
    expect(agentsApi.revokeAgentSession).toHaveBeenCalledWith(5);
    expect(await screen.findByTestId("lead-revoked")).toHaveTextContent("lead-2 revoked.");
  });
});
