import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { ProjectResources, WorkspaceResources } from "../../api/types";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()),
  getResources: vi.fn(),
  refreshResources: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as workspace from "../../api/workspace";
import { appEvent, installEventSource, openEventStream } from "../../test/eventSource";
import { LIVE_POLL_MS } from "../shared/pollPeriods";

const project = (over: Partial<ProjectResources>): ProjectResources => ({
  slug: "cta", name: "Chess Trainer App", jira_key: "CTA", conf: "/p/cta/stack.d/resources.conf", checked_at: "2026-11-26T09:00:00Z",
  summary: {
    name_prefix: "cta", instances: [2, 31], block: [20000, 20127], ports_per_instance: 4, subnet: "", main_ports: { MAIN_WEB_PORT: 5173 },
    kinds: [
      { kind: "issue", range: [16, 31], ports: [20060, 20123] },
      { kind: "playground", range: [8, 15], ports: [20028, 20059] },
      { kind: "job", range: [4, 7], ports: [20012, 20027] },
      { kind: "trial", range: [2, 3], ports: [20004, 20011] },
    ],
  },
  check: { exit_code: 0, rows: [{ name: "keys", status: "OK", detail: "NAME_PREFIX=cta" }, { name: "port_block", status: "OK", detail: "20000-20999" }] },
  instances: [{ n: 47, issue_key: "CTA-271", state: "running", ports: [20460, 20469], conflicts: [] }],
  ...over,
});

const DATA: WorkspaceResources = {
  projects: [
    project({}),
    project({
      slug: "scratch", name: "Scratch", jira_key: "SCR", instances: [],
      summary: { name_prefix: "scratch", instances: [1, 100], block: [20500, 21499], ports_per_instance: 10, subnet: "10.231.0.0/16", main_ports: {} },
      check: { exit_code: 1, rows: [{ name: "port_block", status: "FAIL", detail: "20500-21499 overlaps cta (20000-20999)" }, { name: "subnet", status: "FAIL", detail: "10.231.0.0/16 is also jsw's" }] },
    }),
    project({ slug: "plain", name: "Plain", conf: "", summary: null, check: null, instances: [] }),
  ],
  extra: [{ conf: "/home/u/controlfreak/stack.d/resources.conf", summary: { name_prefix: "controlfreak", instances: [1, 250], block: [21000, 21999], ports_per_instance: null, subnet: "10.229.0.0/16", main_ports: {} }, error: "" }],
};

const setUp = (staff: boolean) => {
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });
  vi.mocked(workspace.getResources).mockResolvedValue(DATA);
};

beforeEach(() => vi.clearAllMocks());
afterEach(() => vi.useRealTimers());

describe("the Resources screen", () => {
  it("shows every project's claim and its N's, flags a clash as the check said it, and is in the sidebar", async () => {
    setUp(false);
    renderApp("/resources");
    expect(await screen.findByRole("heading", { level: 1, name: "Resources" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Resources" })).toHaveAttribute("aria-current", "page");
    const table = await screen.findByTestId("resources-table");
    const cta = within(table).getByRole("row", { name: /Chess Trainer App/ });
    expect(cta).toHaveTextContent("20000–20127");
    // Item 496: each kind's range on its own line, with the ports it covers.
    expect(screen.getByTestId("resources-kind-cta-issue")).toHaveTextContent("Issues 16–31 · ports 20060–20123");
    expect(screen.getByTestId("resources-kind-cta-playground")).toHaveTextContent("Playgrounds 8–15 · ports 20028–20059");
    expect(screen.getByTestId("resources-kind-cta-job")).toHaveTextContent("Jobs 4–7 · ports 20012–20027");
    expect(screen.getByTestId("resources-kind-cta-trial")).toHaveTextContent("Trials 2–3 · ports 20004–20011");
    // A summary from an app that predates them: the span alone.
    expect(within(table).getByRole("row", { name: /Scratch/ })).toHaveTextContent("1–100");
    expect(screen.queryByTestId("resources-kinds-scratch")).not.toBeInTheDocument();
    expect(cta).toHaveTextContent("47 · CTA-271 20460–20469");
    expect(cta).toHaveTextContent("main_web 5173");
    expect(screen.getByTestId("resources-verdict-cta")).toHaveTextContent("No clash");
    expect(screen.getByTestId("resources-verdict-scratch")).toHaveTextContent("Clash");
    const clash = screen.getByTestId("resources-clash-scratch");
    expect(clash).toHaveTextContent("port_block: 20500-21499 overlaps cta (20000-20999)");
    expect(clash).toHaveTextContent("subnet: 10.231.0.0/16 is also jsw's");
    expect(within(clash).getByRole("link", { name: "Open its instances" })).toHaveAttribute("href", "/projects/scratch/instances");
    expect(screen.getByTestId("resources-extra")).toHaveTextContent("controlfreak · 21000–21999 · 10.229.0.0/16 · /home/u/controlfreak/stack.d/resources.conf");
    expect(screen.getByTestId("resources-without-conf")).toHaveTextContent("Without a stack.d/resources.conf: Plain.");
    expect(screen.queryByTestId("resources-refresh")).not.toBeInTheDocument();
    await expectNoAxeViolations(document.documentElement);
  });

  it("lets staff check them now, and reads again while the checks run", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    setUp(true);
    vi.mocked(workspace.refreshResources).mockResolvedValue({ ...DATA, asked: ["cta", "scratch"] });
    renderApp("/resources");
    const button = await screen.findByRole("button", { name: "Check them now" });
    await userEvent.click(button);
    expect(workspace.refreshResources).toHaveBeenCalled();
    expect(await screen.findByRole("button", { name: "Checking…" })).toBeDisabled();
    vi.mocked(workspace.getResources).mockResolvedValue({ ...DATA, projects: [project({})] });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS);
    });
    await waitFor(() => expect(screen.queryByTestId("resources-clash-scratch")).not.toBeInTheDocument());
  });

  it("waits for each project's read to say it is done, without polling while the event stream is up (JSW-42)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    installEventSource();
    setUp(true);
    vi.mocked(workspace.refreshResources).mockResolvedValue({ ...DATA, asked: ["cta", "scratch"] });
    renderApp("/resources");
    const stream = openEventStream();
    await userEvent.click(await screen.findByRole("button", { name: "Check them now" }));
    expect(await screen.findByRole("button", { name: "Checking…" })).toBeDisabled();
    const reads = vi.mocked(workspace.getResources).mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(LIVE_POLL_MS * 5);
    });
    expect(workspace.getResources).toHaveBeenCalledTimes(reads);
    stream.send(appEvent({ type: "instances.refreshed", project_slug: "cta" }));
    await waitFor(() => expect(workspace.getResources).toHaveBeenCalledTimes(reads + 1));
    expect(screen.getByRole("button", { name: "Checking…" })).toBeDisabled();  // scratch hasn't said yet
    vi.mocked(workspace.getResources).mockResolvedValue({ ...DATA, projects: [project({})] });
    stream.send(appEvent({ type: "instances.refreshed", project_slug: "scratch" }));
    expect(await screen.findByRole("button", { name: "Check them now" })).toBeEnabled();
    await waitFor(() => expect(screen.queryByTestId("resources-clash-scratch")).not.toBeInTheDocument());
  });

  it("reads once when the stream comes back while a read is awaited: what was missed meanwhile (JSW-67)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    installEventSource();
    setUp(true);
    vi.mocked(workspace.refreshResources).mockResolvedValue({ ...DATA, asked: ["cta"] });
    renderApp("/resources");
    const stream = openEventStream();
    await userEvent.click(await screen.findByRole("button", { name: "Check them now" }));
    expect(await screen.findByRole("button", { name: "Checking…" })).toBeDisabled();
    stream.fail();
    const reads = vi.mocked(workspace.getResources).mock.calls.length;
    stream.open();
    await act(async () => undefined);
    expect(workspace.getResources).toHaveBeenCalledTimes(reads + 1);
    // Not awaiting any read: a reconnect reads nothing.
    stream.send(appEvent({ type: "instances.refreshed", project_slug: "cta" }));
    expect(await screen.findByRole("button", { name: "Check them now" })).toBeEnabled();
    const done = vi.mocked(workspace.getResources).mock.calls.length;
    stream.fail();
    stream.open();
    await act(async () => undefined);
    expect(workspace.getResources).toHaveBeenCalledTimes(done);
  });
});
