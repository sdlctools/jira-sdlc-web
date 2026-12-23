import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";
import type { Station, StationReadyState, StationRepo, Stations } from "../../api/stations";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/stations", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/stations")>()),
  getStations: vi.fn(),
  addStation: vi.fn(),
  repairStation: vi.fn(),
  checkStation: vi.fn(),
  removeStation: vi.fn(),
  setStationWebUrl: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as api from "../../api/stations";

const signIn = (staff: boolean) =>
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });

const repo = (name: string, over: Partial<StationRepo> = {}): StationRepo => ({ repo: name, commit: "4b9f1c2", branch: "development", state: "same", behind: 0, ahead: 0, ...over });

const station = (over: Partial<Station> = {}): Station => ({
  id: 4, name: "pc2", kind: "pc", url: "http://10.0.0.3:8590", hub: false, added_by: "s", created: "2026-11-28T10:00:00Z",
  paired_at: "2026-11-28T10:00:00Z", session: "station-1 for s", token_expires_at: "2026-11-28T22:00:00Z", token_state: "live",
  checked_at: "2026-11-28T10:05:00Z", last_seen_at: "2026-11-28T10:05:00Z", health: "ok", api_version: 1, events_version: 1,
  refusal: "", live_runs: 2, web_url: "", cursor: 42, pulled_at: "2026-11-28T10:06:00Z", pull_error: "", pull_stopped: "",
  stale: false, stale_after_s: 120, ready: { state: "ready", detail: "" }, repos: [repo("workspace"), repo("jira-sdlc-web")],
  update: { at: "2026-11-28T09:00:00Z", ok: true, kind: "", reason: "", by: "autostart" }, renewed_at: null, renew_error: "", ...over,
});

const hub = station({ id: null, name: "this hub", url: "http://127.0.0.1:8590", hub: true, session: "", token_state: "none",
  token_expires_at: null, live_runs: 0, cursor: null, pulled_at: null, ready: null });

const payload = (rows: Station[] = [station()]): Stations => ({
  stations: [hub, ...rows],
  kinds: [{ kind: "pc", offered: true }, { kind: "cluster", offered: false }, { kind: "service", offered: false }],
  version: { api: 1, events: 1 },
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.getStations).mockResolvedValue(payload());
});

describe("Settings → Stations", () => {
  it("lists the hub first, then each station ready with its code, update, pairing and live runs, and passes axe", async () => {
    signIn(true);
    renderApp("/settings/stations");
    expect(await screen.findByRole("tab", { name: "Stations", selected: true })).toBeInTheDocument();
    const list = await screen.findByRole("list", { name: "Stations" });
    const [first, second] = within(list).getAllByRole("listitem");
    expect(within(first).getByRole("heading")).toHaveTextContent("This hub");
    expect(first).toHaveTextContent("jira-sdlc-web 4b9f1c2");
    expect(within(first).queryByRole("button")).not.toBeInTheDocument();
    expect(screen.queryByTestId("station-this hub-ready")).not.toBeInTheDocument();
    expect(within(second).getByRole("heading")).toHaveTextContent("pc2");
    expect(screen.getByTestId("station-pc2-ready")).toHaveTextContent("Ready");
    expect(screen.queryByTestId("station-pc2-why")).not.toBeInTheDocument();
    expect(second).toHaveTextContent("api 1 · events 1");
    expect(second).toHaveTextContent("station-1 for s");
    expect(screen.getByTestId("station-pc2-repo-workspace")).toHaveTextContent("same as this hub");
    expect(screen.getByTestId("station-pc2-facts-update")).toHaveTextContent("Done");
    expect(screen.getByTestId("station-pc2-token")).toHaveTextContent("Live");
    expect(screen.getByTestId("station-pc2-link-pairing")).toHaveTextContent("renews itself");
    await expectNoAxeViolations(screen.getByTestId("stations-tab"));
  });

  it("says the one reason a station isn't ready, with what to do about it", async () => {
    signIn(true);
    const reason = (name: string, state: StationReadyState, over: Partial<Station> = {}, detail = "") =>
      station({ id: name.length * 100 + name.charCodeAt(2), name, ready: { state, detail }, ...over });
    vi.mocked(api.getStations).mockResolvedValue(payload([
      reason("off", "off", { health: "down", refusal: "no answer from http://10.0.0.3:8590: timed out" }, "no answer from http://10.0.0.3:8590: timed out"),
      reason("old", "unpaired", { token_state: "expired", health: "refused", refusal: "the station refused its token: re-pair it" }),
      reason("rev", "unpaired", { health: "refused", pull_stopped: "the station refused its token (pc2-hub's session was revoked): re-pair it" }, "the station refused its token (pc2-hub's session was revoked): re-pair it"),
      reason("beh", "update", { repos: [repo("workspace"), repo("jira-sdlc-web", { state: "behind", behind: 12 })] }),
      reason("ahd", "dagster", { repos: [repo("workspace", { state: "ahead", behind: 0, ahead: 1 }), repo("jira-sdlc-web", { state: "diverged", behind: 2, ahead: 3 }), repo("jira-sdlc-plugin", { state: "unknown", behind: null, ahead: null })] }),
      reason("dum", "off", { repos: [], update: null, renew_error: "its version can't renew the pairing yet" }),
      reason("mis", "version", {}, "version mismatch: the station speaks api 2"),
      reason("dag", "dagster", {}, "no answer: Connection refused"),
      reason("upd", "update", { update: { at: "2026-11-28T09:00:00Z", ok: false, kind: "failed", reason: "Migrate failed", by: "autostart" } }, "Migrate failed"),
      reason("new", "unchecked", { health: "" }),
    ]));
    renderApp("/settings/stations");
    expect(await screen.findByTestId("station-off-why")).toHaveTextContent("It doesn't answer");
    // Its words once: the refusal and the reason are the same.
    expect(screen.getByTestId("station-off")).toHaveTextContent(/^(?!.*timed out.*timed out)/);
    expect(screen.getByTestId("station-old-ready")).toHaveTextContent("Not paired");
    expect(screen.getByTestId("station-old-why")).toHaveTextContent("Its pairing ended");
    expect(screen.queryByTestId("station-old-refusal")).not.toBeInTheDocument(); // the same said twice
    expect(screen.getByTestId("station-rev-token")).toHaveTextContent("Refused: re-pair");
    expect(screen.getByTestId("station-rev-link-pairing")).not.toHaveTextContent("renews itself");
    expect(screen.getByTestId("station-rev-detail")).toHaveTextContent("was revoked");
    expect(screen.queryByTestId("station-beh-note")).not.toBeInTheDocument(); // the reason alone; how far is on the repo's line
    expect(screen.getByTestId("station-beh-repo-jira-sdlc-web")).toHaveTextContent("12 commits behind");
    expect(screen.getByTestId("station-ahd-repo-workspace")).toHaveTextContent("1 commit ahead");
    expect(screen.getByTestId("station-ahd-repo-jira-sdlc-web")).toHaveTextContent("2 behind and 3 ahead");
    expect(screen.getByTestId("station-ahd-repo-jira-sdlc-plugin")).toHaveTextContent("a commit this hub doesn't have");
    expect(screen.getByTestId("station-dum-renew-error")).toHaveTextContent("can't renew");
    expect(screen.getByTestId("station-dum-link-pairing")).not.toHaveTextContent("renews itself");
    expect(screen.getByTestId("station-mis-why")).toHaveTextContent("don't speak the same version");
    expect(screen.getByTestId("station-mis-detail")).toHaveTextContent("speaks api 2");
    expect(screen.getByTestId("station-dag-why")).toHaveTextContent("Its Dagster isn't running");
    expect(screen.getByTestId("station-upd-why")).toHaveTextContent("Migrate failed");
    expect(screen.getByTestId("station-new-ready")).toHaveTextContent("Not checked");
    await expectNoAxeViolations(screen.getByTestId("stations-tab"));
  });

  it("is ready with other code too, a note beside it saying how far", async () => {
    signIn(true);
    const cases: [string, StationRepo[], string][] = [
      ["same", [repo("workspace"), repo("jira-sdlc-web")], ""],
      ["one", [repo("workspace"), repo("jira-sdlc-web", { state: "behind", behind: 1 })], "1 commit behind"],
      ["behind", [repo("workspace", { state: "behind", behind: 1 }), repo("jira-sdlc-web", { state: "behind", behind: 2 })], "3 commits behind"],
      ["ahead", [repo("workspace"), repo("jira-sdlc-web", { state: "ahead", ahead: 2 })], "2 commits ahead"],
      ["both", [repo("workspace", { state: "ahead", ahead: 1 }), repo("jira-sdlc-web", { state: "behind", behind: 4 })], "4 behind and 1 ahead"],
      ["unknown", [repo("workspace", { state: "behind", behind: 1 }), repo("jira-sdlc-web", { state: "unknown", behind: null, ahead: null })], "its code differs"],
      ["silent", [], "its code differs"],
    ];
    vi.mocked(api.getStations).mockResolvedValue(payload(cases.map(([name, repos], i) => station({ id: 10 + i, name, repos }))));
    renderApp("/settings/stations");
    for (const [name, , note] of cases) {
      expect(await screen.findByTestId(`station-${name}-ready`)).toHaveTextContent("Ready");
      expect(screen.queryByTestId(`station-${name}-why`)).not.toBeInTheDocument();
      if (note) expect(screen.getByTestId(`station-${name}-note`)).toHaveTextContent(note);
      else expect(screen.queryByTestId(`station-${name}-note`)).not.toBeInTheDocument();
    }
    await expectNoAxeViolations(screen.getByTestId("stations-tab"));
  });

  it("offers Re-pair on every station, first of its actions", async () => {
    signIn(true);
    vi.mocked(api.getStations).mockResolvedValue(payload([station(), station({ id: 5, name: "pc3", token_state: "expired", ready: { state: "unpaired", detail: "" } })]));
    renderApp("/settings/stations");
    for (const name of ["pc2", "pc3"]) {
      const card = await screen.findByTestId(`station-${name}`);
      expect(within(card).getAllByRole("button")[0]).toHaveAccessibleName(`Re-pair ${name}`);
    }
  });

  it("adds a station with its start code; only pc is offered", async () => {
    signIn(true);
    vi.mocked(api.addStation).mockResolvedValue({ station: station() });
    const user = userEvent.setup();
    renderApp("/settings/stations");
    await user.click(await screen.findByTestId("stations-new"));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("combobox", { name: "Kind" }));
    expect(await screen.findByRole("option", { name: "Cluster (not offered yet)" })).toHaveAttribute("aria-disabled", "true");
    await user.click(screen.getByRole("option", { name: "PC" }));
    await user.type(screen.getByTestId("stations-form-name"), "pc2");
    await user.type(screen.getByTestId("stations-form-url"), "http://10.0.0.3:8590");
    await user.type(screen.getByTestId("stations-form-code"), "the-code");
    await user.type(screen.getByTestId("stations-form-web"), "http://10.0.0.3:8790");
    await user.click(within(dialog).getByRole("button", { name: "Add" }));
    expect(api.addStation).toHaveBeenCalledWith({ name: "pc2", kind: "pc", url: "http://10.0.0.3:8590", code: "the-code", web_url: "http://10.0.0.3:8790" });
    expect(await screen.findByTestId("stations-added")).toHaveTextContent("pc2 added.");
    expect(api.getStations).toHaveBeenCalledTimes(2);
  });

  it("says why an add was refused, in the dialog", async () => {
    signIn(true);
    vi.mocked(api.addStation).mockRejectedValue(new ApiError(400, "x", { error: "the station refused the code: this start code isn't valid (each works once)" }));
    const user = userEvent.setup();
    renderApp("/settings/stations");
    await user.click(await screen.findByTestId("stations-new"));
    await user.type(screen.getByTestId("stations-form-name"), "pc2");
    await user.type(screen.getByTestId("stations-form-url"), "http://10.0.0.3:8590");
    await user.type(screen.getByTestId("stations-form-code"), "used");
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Add" }));
    expect(await screen.findByTestId("stations-form-refused")).toHaveTextContent("each works once");
  });

  it("re-pairs, checks and removes a station", async () => {
    signIn(true);
    vi.mocked(api.repairStation).mockResolvedValue({ station: station() });
    vi.mocked(api.checkStation).mockResolvedValue({ station: station() });
    vi.mocked(api.removeStation).mockResolvedValue({ removed: 4 });
    const user = userEvent.setup();
    renderApp("/settings/stations");
    await user.click(await screen.findByRole("button", { name: "Check pc2 now" }));
    expect(api.checkStation).toHaveBeenCalledWith(4);
    await user.click(screen.getByRole("button", { name: "Re-pair pc2" }));
    await user.type(screen.getByTestId("stations-repair-code"), "new-code");
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Re-pair" }));
    expect(api.repairStation).toHaveBeenCalledWith(4, "new-code");
    expect(await screen.findByTestId("stations-repaired")).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Remove pc2" }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Remove" }));
    expect(api.removeStation).toHaveBeenCalledWith(4);
    expect(await screen.findByTestId("stations-removed")).toHaveTextContent("pc2 removed.");
  });

  it("says each station's pull: pulling, stale, or stopped with its reason (JSW-46)", async () => {
    signIn(true);
    vi.mocked(api.getStations).mockResolvedValue(payload([
      station(),
      station({ id: 5, name: "pc3", stale: true, pull_error: "no answer from http://10.0.0.4:8590: [Errno 111] Connection refused" }),
      station({ id: 6, name: "pc4", stale: true, pull_stopped: "version mismatch: the station speaks api 2 and events 1, this hub api 1 and events 1: update the older one" }),
    ]));
    renderApp("/settings/stations");
    expect(await screen.findByTestId("station-pc2-pull")).toHaveTextContent("Pulling");
    expect(screen.getByTestId("station-pc3-pull")).toHaveTextContent("Stale");
    expect(screen.getByTestId("station-pc3-pull-reason")).toHaveTextContent("Connection refused");
    expect(screen.getByTestId("station-pc4-pull")).toHaveTextContent("Stopped");
    expect(screen.getByTestId("station-pc4-pull-reason")).toHaveTextContent("version mismatch");
    await expectNoAxeViolations(screen.getByTestId("stations-tab"));
  });

  it("sets a station's web address, where its copied runs link", async () => {
    signIn(true);
    vi.mocked(api.setStationWebUrl).mockResolvedValue({ station: station({ web_url: "http://10.0.0.3:8790" }) });
    const user = userEvent.setup();
    renderApp("/settings/stations");
    await user.click(await screen.findByRole("button", { name: "Set pc2's web address" }));
    await user.type(screen.getByTestId("stations-web-url"), "http://10.0.0.3:8790");
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Save" }));
    expect(api.setStationWebUrl).toHaveBeenCalledWith(4, "http://10.0.0.3:8790");
    expect(await screen.findByTestId("stations-web-saved")).toHaveTextContent("pc2's web address saved.");
  });

  it("shows the list to anyone, its actions to staff only", async () => {
    signIn(false);
    renderApp("/settings/stations");
    expect(await screen.findByTestId("stations-staff-only")).toBeInTheDocument();
    await screen.findByText("pc2");
    expect(screen.queryByTestId("stations-new")).not.toBeInTheDocument();
    expect(screen.queryByTestId("station-pc2-check")).not.toBeInTheDocument();
  });
});
