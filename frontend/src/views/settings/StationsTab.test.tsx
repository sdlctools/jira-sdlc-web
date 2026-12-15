import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";
import type { Station, Stations } from "../../api/stations";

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

const station = (over: Partial<Station> = {}): Station => ({
  id: 4, name: "pc2", kind: "pc", url: "http://10.0.0.3:8590", hub: false, added_by: "s", created: "2026-11-28T10:00:00Z",
  paired_at: "2026-11-28T10:00:00Z", session: "station-1 for s", token_expires_at: "2026-11-28T22:00:00Z", token_state: "live",
  checked_at: "2026-11-28T10:05:00Z", last_seen_at: "2026-11-28T10:05:00Z", health: "ok", api_version: 1, events_version: 1,
  refusal: "", live_runs: 2, web_url: "", cursor: 42, pulled_at: "2026-11-28T10:06:00Z", pull_error: "", pull_stopped: "",
  stale: false, stale_after_s: 120, ...over,
});

const hub = station({ id: null, name: "this hub", url: "http://127.0.0.1:8590", hub: true, session: "", token_state: "none",
  token_expires_at: null, live_runs: 0, cursor: null, pulled_at: null });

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
  it("lists the hub first, then each station with its version, health, token and live runs, and passes axe", async () => {
    signIn(true);
    renderApp("/settings/stations");
    expect(await screen.findByRole("tab", { name: "Stations", selected: true })).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: "Stations" });
    await waitFor(() => expect(within(table).getAllByRole("row")).toHaveLength(3));
    const [, first, second] = within(table).getAllByRole("row");
    expect(first).toHaveTextContent("This hub");
    expect(first).toHaveTextContent("None (loopback)");
    expect(second).toHaveTextContent("pc2");
    expect(second).toHaveTextContent("api 1 · events 1");
    expect(second).toHaveTextContent("station-1 for s");
    expect(screen.getByTestId("station-pc2-health")).toHaveTextContent("OK");
    expect(screen.getByTestId("station-pc2-token")).toHaveTextContent("Live");
    expect(within(first).queryByRole("button")).not.toBeInTheDocument();
    await expectNoAxeViolations(screen.getByTestId("stations-tab"));
  });

  it("shows a version mismatch on its row with its reason, and an expiring or expired token", async () => {
    signIn(true);
    vi.mocked(api.getStations).mockResolvedValue(payload([
      station({ refusal: "version mismatch: the station speaks api 2 and events 1, this hub api 1 and events 1: update the older one", api_version: 2, live_runs: null }),
      station({ id: 5, name: "pc3", token_state: "expires_soon" }),
      station({ id: 6, name: "pc4", token_state: "expired", health: "refused", refusal: "the station refused its token (station-1's session expired): re-pair it" }),
    ]));
    renderApp("/settings/stations");
    expect(await screen.findByTestId("station-pc2-refusal")).toHaveTextContent("version mismatch: the station speaks api 2");
    expect(screen.getByTestId("station-pc3-token")).toHaveTextContent("Expires soon");
    expect(screen.getByTestId("station-pc4-token")).toHaveTextContent("Expired: re-pair");
    expect(screen.getByTestId("station-pc4-health")).toHaveTextContent("Refused");
    expect(screen.getByTestId("station-pc4-refusal")).toHaveTextContent("re-pair it");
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
