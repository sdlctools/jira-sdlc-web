import { beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";
import type { AwayGrant } from "../../api/agents";
import { ApiError } from "../../api/client";
import type { LeadConversation, LeadDetail, LeadView } from "../../api/lead";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/agents", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/agents")>()),
  revokeAgentSession: vi.fn(),
}));
vi.mock("../../api/lead", () => ({
  getLeadView: vi.fn(), createLeadConversation: vi.fn(), setAway: vi.fn(), saveInstructions: vi.fn(), getLeadDetail: vi.fn(),
  getHandoverEstimate: vi.fn(), queueHandoverRun: vi.fn(), getLeadRecap: vi.fn(), getInstructions: vi.fn(),
}));
vi.mock("../../api/leadThreads", () => ({ listThreads: vi.fn(), addThread: vi.fn(), editThread: vi.fn(), closeThread: vi.fn(), reopenThread: vi.fn() }));
import * as authApi from "../../api/auth";
import * as agentsApi from "../../api/agents";
import * as api from "../../api/lead";
import * as threadsApi from "../../api/leadThreads";

const signIn = (staff: boolean) =>
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });

const BOXES = ["merge", "done", "wipe", "approve", "answer", "permission"];
const away = (over: Partial<AwayGrant> = {}): AwayGrant => ({
  on: false, until: null, ended: false, boxes: Object.fromEntries(BOXES.map((b) => [b, false])), in_force: [], set_by: "", set_at: null, ...over,
});

const lead = (over: Partial<LeadConversation> = {}): LeadConversation => ({
  id: 5, label: "lead-2", role: "lead", lane: [], scopes: ["read", "run", "answer", "sync", "command", "plan", "merge"], for: "s",
  name: "lead-2 for s", state: "live", created: "2026-11-29T10:00:00Z", expires_at: null, renewed_at: null, code_expires_at: "2026-11-29T10:10:00Z",
  exchanged_at: "2026-11-29T10:01:00Z", revoked_at: null, revoked_by: "", ended_how: "", conversation_id: "c0ffee00-0000-4000-8000-000000000002",
  last_call_at: "2026-11-29T10:05:00Z", last_call: "GET /api/v1/agent/me/", holds_seat: true, away: away(),
  previous: { id: 4, label: "lead-1" }, next: null, conversation: { id: 77, project: "jsw", cost_usd: 13.5 },
  instructions_version: 2, handover: null, handover_run: null, handover_conversation: null,
  start_brief: { of: { id: 4, label: "lead-1" }, version: 2, without: false }, ...over,
});

const past = lead({
  id: 4, label: "lead-1", name: "lead-1 for s", state: "handed_over", revoked_at: "2026-11-29T10:01:00Z", revoked_by: "handover to lead-2",
  ended_how: "handover", conversation_id: "c0ffee00-0000-4000-8000-000000000001", holds_seat: false, previous: null,
  next: { id: 5, label: "lead-2" }, conversation: null, exchanged_at: "2026-11-28T09:00:00Z", start_brief: null,
});

const view = (over: Partial<LeadView> = {}): LeadView => ({
  lead: lead(), waiting: [], past: [past],
  boxes: [
    ...BOXES.map((box) => ({ box, name: box, what: box, risky: box === "permission", available: true })),
    { box: "land-story", name: "Land a story", what: "land a story into development", risky: false, available: true },
  ],
  code_minutes: 10, instructions: { version: 2, text: "- jsw first", by: "s", at: "2026-11-29T09:00:00Z" },
  predecessor: { id: 5, label: "lead-2", live: true, handover: true, handover_run: null }, ...over,
});

const BRIEF = { version: 1, text: "The user wants blue.\nNext: the header.", how: "lead" as const, by: "lead-1 for s", at: "2026-11-29T10:00:30Z", run: null };

/** "New lead conversation" once the view has loaded: it is disabled until then, and a click on it is refused. */
const newLead = async () => {
  const button = await screen.findByTestId("lead-new");
  await waitFor(() => expect(button).toBeEnabled());
  return button;
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.getLeadView).mockResolvedValue(view());
  vi.mocked(threadsApi.listThreads).mockResolvedValue({ threads: [], counts: { open: 0, closed: 0 } });  // LeadThreads.test.tsx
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
    // The line as the app built it: the instructions inline, the brief after the code, newlines kept.
    const line = "claude --plugin-dir '/p' --append-system-prompt '- jsw first\n- it'\\''s \"quoted\"' '/jira-sdlc:lead the-code\nHandover brief of lead-2 (v1, written by the lead):\n\nNext: the header.'";
    vi.mocked(api.createLeadConversation).mockResolvedValue({
      session: lead({ id: 6, label: "lead-3", name: "lead-3 for s", state: "waiting", holds_seat: false }),
      code: "the-code", command: line });
    renderApp("/settings/lead");
    await userEvent.click(await newLead());  // its predecessor has a brief: no gate
    expect(api.createLeadConversation).toHaveBeenCalledWith({ withoutBrief: false });
    const shown = await screen.findByTestId("lead-code");
    expect(shown).toHaveTextContent("Start lead-3 for s");
    expect(screen.getByTestId("lead-code-command")).toHaveValue(line);  // shown wrapped, as written, copied exact
    expect(shown).toHaveTextContent("lead-2 ends: that is the handover");
    expect(shown).toHaveTextContent("If you never run it, lead-2 stays the lead.");
    await userEvent.click(screen.getByTestId("lead-code-done"));
    expect(screen.queryByTestId("lead-code")).not.toBeInTheDocument();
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
    // JSW-73: a story's landing has its own box now, tickable like the others.
    expect(screen.getByTestId("lead-away-box-land-story")).not.toBeChecked();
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

  // The tests run in UTC (vite.config.ts), where a time shown or saved as UTC looks right: this one is elsewhere.
  it("shows away mode's end in the reader's own time zone, and saves what they write there, summer and winter", async () => {
    vi.stubEnv("TZ", "Asia/Jerusalem");
    onTestFinished(() => void vi.unstubAllEnvs());
    signIn(true);
    vi.mocked(api.getLeadView).mockResolvedValue(view({ lead: lead({ away: away({ on: true, until: "2030-07-15T18:30:00Z", set_by: "s", set_at: "2026-11-29T08:00:00Z" }) }) }));
    vi.mocked(api.setAway).mockResolvedValue(view());
    const user = userEvent.setup();
    renderApp("/settings/lead");
    const until = await screen.findByTestId("lead-away-until");
    expect(until).toHaveValue("2030-07-15T21:30");
    expect(screen.getByTestId("lead-away-status")).toHaveTextContent("On until Jul 15, 2030, 9:30 PM");
    await user.clear(until);
    await user.type(until, "2030-12-15T21:30");
    await user.click(screen.getByRole("button", { name: "Save away mode" }));
    expect(api.setAway).toHaveBeenCalledWith({ on: true, boxes: [], until: "2030-12-15T19:30:00.000Z" });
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

  it("saves the standing instructions as a new version, and says which one each lead started with", async () => {
    signIn(true);
    vi.mocked(api.saveInstructions).mockResolvedValue({ version: 3, text: "- jsw first\n- be brief", by: "s", at: "2026-11-29T11:00:00Z" });
    const user = userEvent.setup();
    renderApp("/settings/lead");
    expect(await screen.findByTestId("lead-instructions-version")).toHaveTextContent("Version 2, saved by s,");
    expect(screen.getByTestId("lead-instructions-save")).toBeDisabled();
    await user.type(screen.getByTestId("lead-instructions-text"), "\n- be brief");
    await user.click(screen.getByRole("button", { name: "Save a new version" }));
    expect(api.saveInstructions).toHaveBeenCalledWith("- jsw first\n- be brief");
    expect(await screen.findByTestId("lead-instructions-saved")).toHaveTextContent("Version 3 saved.");
    expect(screen.getByTestId("lead-live-instructions")).toHaveTextContent("v2");
    expect(screen.getByTestId("lead-row-4-instructions")).toHaveTextContent("v2");
  });

  const RUN = { id: 31, status: "queued", outcome: "", by: "s", created: "2026-11-29T11:00:00Z", finished: null, cost_usd: null, error: "",
    session_id: "", project: "jsw", refused: "" };
  const ESTIMATE = { available: true, reason: "", context: 340000, model: "claude-opus-5-5",
    model_from: "the model of its last turn: it used 2 (claude-fable-5-2, claude-opus-5-5)", cost_usd: 3.48, project: "jsw", cwd: "/w" };
  const NEW = { session: lead({ id: 6, label: "lead-3", name: "lead-3 for s", state: "waiting" }), code: "c", command: "claude '/jira-sdlc:lead c'" };

  it("holds the new lead while the live predecessor has no brief, and goes on once it writes one (its /jira-sdlc:handover)", async () => {
    signIn(true);
    const gate = view({ predecessor: { id: 5, label: "lead-2", live: true, handover: false, handover_run: null } });
    vi.mocked(api.getLeadView).mockResolvedValue(gate);
    vi.mocked(api.getHandoverEstimate).mockResolvedValue(ESTIMATE);
    vi.mocked(api.createLeadConversation).mockResolvedValue(NEW);
    const user = userEvent.setup();
    renderApp("/settings/lead");
    await user.click(await newLead());
    const dialog = await screen.findByRole("dialog", { name: "lead-2 has no handover brief yet" });
    expect(dialog).toHaveTextContent("so the new lead starts with what only lead-2's conversation holds");
    expect(dialog).not.toHaveTextContent("at most");  // backlog 992: a brief has no size to fit any more
    // The three ways on, each its own section.
    expect(within(dialog).getByRole("heading", { name: "Write it in its conversation" })).toBeInTheDocument();
    expect(within(dialog).getByRole("heading", { name: "Make it from its conversation" })).toBeInTheDocument();
    expect(within(dialog).getByRole("heading", { name: "Start without it" })).toBeInTheDocument();
    expect(await within(dialog).findByTestId("lead-ask-cost")).toHaveTextContent("About $3.48");
    await expectNoAxeViolations(dialog);
    expect(api.createLeadConversation).not.toHaveBeenCalled();  // nothing is made while the gate holds
    await user.click(within(dialog).getByRole("button", { name: "Wait for its brief" }));
    expect(within(dialog).getByTestId("lead-ask-awaiting")).toHaveTextContent("Waiting for lead-2's brief");
    expect(api.createLeadConversation).not.toHaveBeenCalled();
    // lead-2 writes its brief (agent.handover_written, read by the fallback poll here): the code is made, once.
    vi.mocked(api.getLeadView).mockResolvedValue(view({ predecessor: { ...gate.predecessor!, handover: true } }));
    expect(await screen.findByTestId("lead-code", {}, { timeout: 8_000 })).toBeInTheDocument();
    expect(api.createLeadConversation).toHaveBeenCalledTimes(1);
    expect(api.createLeadConversation).toHaveBeenCalledWith({ withoutBrief: false });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  }, 20_000);

  it("makes a late handover from an ended predecessor's conversation, with its cost, and waits for its brief", async () => {
    signIn(true);
    vi.mocked(api.getLeadView).mockResolvedValue(view({ lead: null, past: [past],
      predecessor: { id: 4, label: "lead-1", live: false, handover: false, handover_run: null } }));
    vi.mocked(api.getHandoverEstimate).mockResolvedValue(ESTIMATE);
    vi.mocked(api.queueHandoverRun).mockResolvedValue({ run: RUN });
    const user = userEvent.setup();
    renderApp("/settings/lead");
    await user.click(await newLead());
    const dialog = await screen.findByRole("dialog", { name: "lead-1 has no handover brief yet" });
    expect(within(dialog).getByTestId("lead-ask-own-ended")).toHaveTextContent("lead-1 has ended: it can't write its brief any more.");
    expect(within(dialog).queryByRole("button", { name: "Wait for its brief" })).not.toBeInTheDocument();
    expect(within(dialog).getByTestId("lead-ask-model-from")).toHaveTextContent("the model of its last turn: it used 2");
    await user.click(await within(dialog).findByRole("button", { name: "Make the handover ($3.48)" }));
    expect(api.queueHandoverRun).toHaveBeenCalledWith(4);
    expect(await screen.findByTestId("lead-handover-queued")).toHaveTextContent("lead-1's handover is being made (run 31)");
    expect(within(dialog).getByTestId("lead-ask-awaiting")).toHaveTextContent("Waiting for lead-1's brief");
    expect(api.createLeadConversation).not.toHaveBeenCalled();
  });

  it("says why a late handover wrote no brief (too long for a start line), and starts without it when the user chooses so", async () => {
    signIn(true);
    const refused = { ...RUN, status: "done", outcome: "brief_too_long", refused: "the brief is too long for the next lead's start command: the part that carries it would be 104,312 bytes" };
    vi.mocked(api.getLeadView).mockResolvedValue(view({ predecessor: { id: 4, label: "lead-1", live: false, handover: false, handover_run: refused } }));
    vi.mocked(api.getHandoverEstimate).mockResolvedValue({ available: false, reason: "lead-1's conversation x isn't synced on this station",
      context: null, model: "", model_from: "", cost_usd: null, project: null, cwd: "" });
    vi.mocked(api.createLeadConversation).mockResolvedValue(NEW);
    const user = userEvent.setup();
    renderApp("/settings/lead");
    await user.click(await newLead());
    expect(await screen.findByTestId("lead-ask-run-refused")).toHaveTextContent("Handover run 31 wrote no briefthe brief is too long for the next lead's start command");
    expect(await screen.findByTestId("lead-ask-unavailable")).toHaveTextContent("isn't synced on this station");
    expect(screen.getByTestId("lead-ask-make")).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Start without lead-1's brief" }));
    expect(api.createLeadConversation).toHaveBeenCalledWith({ withoutBrief: true });
    expect(await screen.findByTestId("lead-code")).toBeInTheDocument();
  });

  it("shows the app's refusal in the gate: the code is refused while the predecessor has no brief", async () => {
    signIn(true);
    // The view still says lead-2 has a brief (read before it was lost, say): the app's gate decides, and says why.
    const reason = "lead-2 has no handover brief yet: run /jira-sdlc:handover in it, or start without it ({\"without_brief\": true})";
    vi.mocked(api.createLeadConversation).mockRejectedValue(new ApiError(409, reason, { error: reason }));
    renderApp("/settings/lead");
    await userEvent.click(await newLead());
    expect(await screen.findByTestId("lead-refused")).toHaveTextContent("lead-2 has no handover brief yet: run /jira-sdlc:handover in it");
    expect(screen.queryByTestId("lead-code")).not.toBeInTheDocument();
  });

  it("shows each lead's handover or none, and opens its brief, what it started with and its recap in place", async () => {
    signIn(true);
    vi.mocked(api.getLeadView).mockResolvedValue(view({ past: [{ ...past, handover: { ...BRIEF, versions: 1 } }] }));
    const detail: LeadDetail = { ...past, handover: { ...BRIEF, versions: 1 }, handovers: [BRIEF], start_brief: { of: { id: 3, label: "lead-0" }, version: 4, without: false },
      start_brief_text: "lead-0's brief\n'$x' `y`" };
    vi.mocked(api.getLeadDetail).mockResolvedValue(detail);
    vi.mocked(api.getLeadRecap).mockResolvedValue({ markdown: "# Recap: lead-1 for s\n## Handover" });
    const user = userEvent.setup();
    renderApp("/settings/lead");
    expect(await screen.findByTestId("lead-row-4-handover")).toHaveTextContent("Written");
    // The brief each lead started with: lead-1 was the first, lead-2 started with lead-1's v2.
    expect(screen.getByTestId("lead-row-4-brief")).toHaveTextContent("No brief: it had no predecessor");
    expect(screen.getByTestId("lead-live-brief")).toHaveTextContent("lead-1's brief v2");
    expect(screen.getByTestId("lead-row-5-handover")).toHaveTextContent("No handover");  // the live one, none yet
    await user.click(screen.getByTestId("lead-row-4-open"));
    const opened = await screen.findByTestId("lead-opened-4");
    expect(await within(opened).findByTestId("lead-opened-4-handover")).toHaveTextContent("The user wants blue. Next: the header.");
    expect(within(opened).getByTestId("lead-opened-4-handover-meta")).toHaveTextContent("Written by lead-1 for s");
    expect(within(opened).getByTestId("lead-opened-4-started")).toHaveTextContent("Instructions v2. lead-0's brief v4, below.");
    expect(within(opened).getByTestId("lead-opened-4-start-brief")).toHaveTextContent("'$x' `y`");
    await user.click(within(opened).getByRole("button", { name: "Show its recap" }));
    expect(await within(opened).findByTestId("lead-opened-4-recap")).toHaveTextContent("## Handover");
    expect(api.getLeadRecap).toHaveBeenCalledWith(4);
    await expectNoAxeViolations(opened);
    await user.click(within(opened).getByRole("button", { name: "Close" }));
    expect(screen.queryByTestId("lead-opened-4")).not.toBeInTheDocument();
  });

  it("says a late handover was made from the lead's conversation, by whom and at what cost", async () => {
    signIn(true);
    const late = { ...BRIEF, how: "late" as const, by: "run 31, asked by s", run: 31 };
    const run = { id: 31, status: "done", outcome: "written", by: "s", created: "2026-11-29T11:00:00Z", finished: "2026-11-29T11:02:00Z",
      cost_usd: 0.23, error: "", session_id: "f0rk", project: "jsw", refused: "" };
    vi.mocked(api.getLeadView).mockResolvedValue(view({ past: [{ ...past, handover: { ...late, versions: 1 }, handover_run: run }] }));
    vi.mocked(api.getLeadDetail).mockResolvedValue({ ...past, handover: { ...late, versions: 1 }, handover_run: run, handovers: [late],
      handover_conversation: { id: 90, project: "jsw", cost_usd: 0.23 }, start_brief: null, start_brief_text: "" });
    const user = userEvent.setup();
    renderApp("/settings/lead");
    expect(await screen.findByTestId("lead-row-4-handover")).toHaveTextContent("Made later");
    await user.click(screen.getByTestId("lead-row-4-open"));
    expect(await screen.findByTestId("lead-opened-4-handover-meta")).toHaveTextContent(
      "Handover made later, from its conversation, by run 31, asked by s,");
    expect(screen.getByTestId("lead-opened-4-handover-meta")).toHaveTextContent("cost $0.23");
    expect(screen.getByTestId("lead-opened-4-handover-conversation")).toHaveAttribute("href", "/projects/jsw/conversations/90");
    expect(screen.getByTestId("lead-opened-4-started")).toHaveTextContent("No brief: it had no predecessor.");
  });
});
