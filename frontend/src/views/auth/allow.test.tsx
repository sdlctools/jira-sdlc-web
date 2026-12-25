import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import type { LoginRequest } from "../../api/loginRequests";
import i18n from "../../i18n";
import { expectNoAxeViolations } from "../../test/axe";
import { appEvent, installEventSource, openEventStream } from "../../test/eventSource";
import { renderApp } from "../../test/renderApp";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/loginRequests", () => ({ listLoginRequests: vi.fn(), getLoginRequest: vi.fn(), allowLoginRequest: vi.fn(), denyLoginRequest: vi.fn() }));
vi.mock("../../api/ideas", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/ideas")>()),
  listWaitingQuestions: vi.fn(() => Promise.resolve({ questions: [], count: 0 })),
}));
vi.mock("../../api/jobs", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/jobs")>()),
  listJobsIn: vi.fn(() => Promise.resolve({ jobs: [] })),
}));
vi.mock("../../api/machineJobs", () => ({ listWaitingMachineJobs: vi.fn(() => Promise.resolve({ jobs: [] })) }));
import * as authApi from "../../api/auth";
import * as api from "../../api/loginRequests";

const REQUEST: LoginRequest = {
  id: "abc123", state: "pending", check: "KXT-479", label: "deploys", scopes: ["read", "run", "answer"], lane: [], hours: 12,
  created: "2026-12-24T10:00:00Z", expires_at: "2026-12-24T10:10:00Z", ends_in_s: 540, conversation_id: "conv-1", conversation: null,
  address: "127.0.0.1", replaces: null, allowed_scopes: [], allowed_hours: null, answered_by: "", answered_at: null, session: null,
};

const setUp = (request: Partial<LoginRequest> = {}, { staff = true, authenticated = true } = {}) => {
  const row = { ...REQUEST, ...request };
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated, username: authenticated ? "admin" : "", is_staff: staff && authenticated, instance: null, station: "pc1", main_url: "" });
  vi.mocked(api.getLoginRequest).mockResolvedValue(row);
  vi.mocked(api.listLoginRequests).mockResolvedValue({ requests: row.state === "pending" ? [row] : [] });
  return row;
};

beforeEach(() => vi.clearAllMocks());

describe("The page a session's sign-in link opens", () => {
  it("says who asks, from where, for what and how long, with the check code, and answers nothing by itself", async () => {
    setUp();
    const { container } = renderApp("/allow/abc123");
    expect(await screen.findByRole("heading", { level: 1, name: "Allow a sign-in" })).toBeInTheDocument();
    expect(await screen.findByTestId("allow-check")).toHaveTextContent("KXT-479");
    const who = screen.getByTestId("allow-who");
    for (const text of ["deploys", "conv-1", "Any issue", "9:00"]) expect(within(who).getByText(text)).toBeInTheDocument();
    expect(who).toHaveTextContent("SSH tunnel");
    expect(screen.getByTestId("allow-sent")).toHaveTextContent("Did somebody send you this link?");
    expect(screen.getAllByRole("checkbox").map((box) => (box as HTMLInputElement).checked)).toEqual([true, true, true]);
    expect(api.allowLoginRequest).not.toHaveBeenCalled();
    expect(api.denyLoginRequest).not.toHaveBeenCalled();
    // The notice is for the other pages.
    expect(screen.queryByTestId("login-requests-notice")).not.toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("allows with the rights and hours made less, then says the session picks it up, then that it is in", async () => {
    installEventSource();
    const row = setUp();
    vi.mocked(api.allowLoginRequest).mockResolvedValue({ ...row, state: "allowed" });
    renderApp("/allow/abc123");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("checkbox", { name: /Start, revise and cancel runs/ }));
    const hours = screen.getByRole("spinbutton", { name: "For how many hours" });
    await user.clear(hours);
    await user.type(hours, "4");
    vi.mocked(api.getLoginRequest).mockResolvedValue({ ...row, state: "allowed" });
    await user.click(screen.getByRole("button", { name: "The codes match: allow" }));
    expect(api.allowLoginRequest).toHaveBeenCalledWith("abc123", { scopes: ["read", "answer"], hours: 4 });
    expect(await screen.findByTestId("allow-outcome")).toHaveTextContent("nothing to copy");
    vi.mocked(api.getLoginRequest).mockResolvedValue({ ...row, state: "collected", session: { id: 3, label: "deploys", expires_at: "2026-12-24T14:00:00Z" } });
    openEventStream().send(appEvent({ type: "agent.login_collected" }));
    await waitFor(() => expect(screen.getByTestId("allow-outcome")).toHaveTextContent("It acts as deploys until"));
    expect(screen.getByTestId("allow-agents")).toHaveAttribute("href", "/settings/agents");
  });

  it("takes no more hours than asked for, and no empty set of rights", async () => {
    setUp({ scopes: ["read"], hours: 2 });
    renderApp("/allow/abc123");
    const user = userEvent.setup();
    const hours = await screen.findByRole("spinbutton", { name: "For how many hours" });
    const allow = screen.getByRole("button", { name: "The codes match: allow" });
    expect(allow).toBeEnabled();
    await user.clear(hours);
    await user.type(hours, "3");
    expect(allow).toBeDisabled();
    await user.clear(hours);
    await user.type(hours, "2");
    expect(allow).toBeEnabled();
    await user.click(screen.getByRole("checkbox"));
    expect(allow).toBeDisabled();
    expect(screen.getByRole("button", { name: "Deny" })).toBeEnabled();
  });

  it("denies", async () => {
    const row = setUp();
    vi.mocked(api.denyLoginRequest).mockResolvedValue({ ...row, state: "denied" });
    renderApp("/allow/abc123");
    const deny = await screen.findByRole("button", { name: "Deny" });
    vi.mocked(api.getLoginRequest).mockResolvedValue({ ...row, state: "denied" });
    await userEvent.setup().click(deny);
    expect(await screen.findByTestId("allow-outcome")).toHaveTextContent("The session got nothing");
    expect(api.allowLoginRequest).not.toHaveBeenCalled();
  });

  it("answered elsewhere meanwhile: a refused click shows what became of it", async () => {
    const row = setUp();
    vi.mocked(api.allowLoginRequest).mockRejectedValue(new ApiError(409, "denied already", { error: "denied already" }));
    renderApp("/allow/abc123");
    const allow = await screen.findByRole("button", { name: "The codes match: allow" });
    vi.mocked(api.getLoginRequest).mockResolvedValue({ ...row, state: "denied" });
    await userEvent.setup().click(allow);
    expect(await screen.findByTestId("allow-outcome")).toHaveTextContent("Denied");
  });

  it("ended while the page is open: says so, with no button left", async () => {
    const row = setUp({ ends_in_s: 1 });
    renderApp("/allow/abc123");
    await screen.findByTestId("allow-check");
    vi.mocked(api.getLoginRequest).mockResolvedValue({ ...row, state: "ended" });
    await waitFor(() => expect(screen.getByTestId("allow-outcome")).toHaveTextContent("This request has ended"), { timeout: 3000 });
    expect(screen.queryByRole("button", { name: "The codes match: allow" })).not.toBeInTheDocument();
  });

  it("shows a label as text, links a known conversation, and says which session it takes the place of", async () => {
    setUp({
      label: "", conversation: { id: 7, project: "jsw" }, replaces: { label: "manager-2", expires_at: "2026-12-24T12:00:00Z" }, lane: ["JSW-1", "JSW-2"],
    });
    renderApp("/allow/abc123");
    expect(await screen.findByText("It gave no name")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "conv-1" })).toHaveAttribute("href", "/projects/jsw/conversations/7");
    expect(screen.getByTestId("allow-replaces")).toHaveTextContent("signed in as manager-2 until");
    expect(screen.getByText("JSW-1, JSW-2")).toBeInTheDocument();
  });

  it("signed out: the app's sign-in first, then back here", async () => {
    setUp({}, { authenticated: false });
    const { router } = renderApp("/allow/abc123");
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    expect(new URLSearchParams(router.state.location.search).get("next")).toBe("/allow/abc123");
    expect(api.getLoginRequest).not.toHaveBeenCalled();
    expect(api.listLoginRequests).not.toHaveBeenCalled();
  });

  it("signed in but not staff: reads and answers nothing", async () => {
    setUp({}, { staff: false });
    renderApp("/allow/abc123");
    expect(await screen.findByTestId("allow-sign-in-hint")).toBeInTheDocument();
    expect(api.getLoginRequest).not.toHaveBeenCalled();
  });

  it("a link the app doesn't know", async () => {
    setUp({ state: "ended" });
    vi.mocked(api.getLoginRequest).mockRejectedValue(new ApiError(404, "no such request", { error: "no such request" }));
    renderApp("/allow/nope");
    expect(await screen.findByTestId("allow-missing")).toHaveTextContent("No such request");
  });

  it("in Hebrew, with the code left to right", async () => {
    setUp();
    await i18n.changeLanguage("he");
    const { container } = renderApp("/allow/abc123");
    expect(await screen.findByRole("heading", { level: 1, name: "אישור כניסה" })).toBeInTheDocument();
    expect(await screen.findByTestId("allow-check")).toHaveAttribute("dir", "ltr");
    expect(screen.getByRole("button", { name: "הקודים זהים: אישור" })).toBeEnabled();
    await expectNoAxeViolations(container);
  });
});

describe("A sign-in request on the other pages", () => {
  it("a notice on every page opens the request and allows nothing by itself", async () => {
    setUp();
    const { container } = renderApp("/about");
    const notice = await screen.findByTestId("login-requests-notice");
    expect(notice).toHaveTextContent("deploys asks to sign in. Check code: KXT-479");
    expect(within(notice).getByRole("link", { name: "See the request" })).toHaveAttribute("href", "/allow/abc123");
    await expectNoAxeViolations(container);
  });

  it("several: the notice counts them and opens Waiting on you, which lists each", async () => {
    setUp();
    vi.mocked(api.listLoginRequests).mockResolvedValue({ requests: [REQUEST, { ...REQUEST, id: "def456", label: "", check: "AAA-222" }] });
    renderApp("/about");
    const notice = await screen.findByTestId("login-requests-notice");
    expect(notice).toHaveTextContent("2 sessions ask to sign in.");
    await userEvent.setup().click(within(notice).getByRole("link", { name: "See the request" }));
    const list = await screen.findByTestId("waiting-sign-ins");
    expect(within(list).getByRole("link", { name: "deploys asks to sign in" })).toHaveAttribute("href", "/allow/abc123");
    expect(within(list).getByRole("link", { name: "A session asks to sign in" })).toHaveAttribute("href", "/allow/def456");
    expect(list).toHaveTextContent("AAA-222");
    expect(screen.queryByTestId("waiting-empty")).not.toBeInTheDocument();
    expect(screen.queryByTestId("login-requests-notice")).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("layout-nav-count-waiting")).toHaveTextContent("2"));
  });

  it("appears on the event and goes once answered", async () => {
    installEventSource();
    setUp({ state: "ended" });
    renderApp("/about");
    await waitFor(() => expect(api.listLoginRequests).toHaveBeenCalled());
    expect(screen.queryByTestId("login-requests-notice")).not.toBeInTheDocument();
    vi.mocked(api.listLoginRequests).mockResolvedValue({ requests: [REQUEST] });
    const stream = openEventStream();
    stream.send(appEvent({ type: "agent.login_requested" }));
    expect(await screen.findByTestId("login-requests-notice")).toBeInTheDocument();
    vi.mocked(api.listLoginRequests).mockResolvedValue({ requests: [] });
    stream.send(appEvent({ type: "agent.login_denied" }));
    await waitFor(() => expect(screen.queryByTestId("login-requests-notice")).not.toBeInTheDocument());
  });

  it("signed out: nothing is asked for or shown", async () => {
    setUp({}, { authenticated: false });
    renderApp("/about");
    await screen.findByRole("heading", { level: 1 });
    expect(api.listLoginRequests).not.toHaveBeenCalled();
    expect(screen.queryByTestId("login-requests-notice")).not.toBeInTheDocument();
  });
});
