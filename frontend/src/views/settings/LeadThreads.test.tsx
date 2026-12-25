import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";

import i18n from "../../i18n";
import { expectNoAxeViolations } from "../../test/axe";
import { appEvent, installEventSource, openEventStream } from "../../test/eventSource";
import AppThemeWithLang from "../../theme/AppThemeWithLang";
import { ApiError } from "../../api/client";
import type { LeadThread } from "../../api/leadThreads";
import LeadThreads from "./LeadThreads";

vi.mock("../../api/leadThreads", () => ({ listThreads: vi.fn(), addThread: vi.fn(), editThread: vi.fn(), closeThread: vi.fn(), reopenThread: vi.fn() }));
import * as api from "../../api/leadThreads";

const thread = (over: Partial<LeadThread>): LeadThread => ({
  id: 1, text: "Say which blue the header gets.", waits_on: "user", ref: "", link: null, may_be_finished: false, status: "open",
  by: "lead-2 for s", created: "2026-12-20T09:00:00Z", closed_at: null, closed_by: "", ending: "", user_change: "", ...over,
});

const OPEN = [
  thread({ id: 1, ref: "idea:19", link: { kind: "idea", label: "19", title: "A calmer header", state: "shaped", path: "/projects/shop/ideas/19", url: "" } }),
  thread({ id: 2, text: "Tell them once the shop is live.", waits_on: "lead", ref: "SHOP-12", may_be_finished: true,
    link: { kind: "issue", label: "SHOP-12", title: "Open the shop", state: "Done", path: "/projects/shop/issues/SHOP-12", url: "" } }),
  thread({ id: 3, text: "The flyer's colours.", waits_on: "the printer's answer", ref: "https://example.com/a", user_change: "edited",
    link: { kind: "page", label: "https://example.com/a", title: "", state: "", path: "", url: "https://example.com/a" } }),
];
const CLOSED = [thread({ id: 4, text: "The logo's size.", status: "closed", closed_at: "2026-12-22T09:00:00Z", closed_by: "s", ending: "It stays as it is." })];

const show = () => render(<AppThemeWithLang><MemoryRouter><LeadThreads /></MemoryRouter></AppThemeWithLang>);

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.listThreads).mockImplementation((status) =>
    Promise.resolve({ threads: status === "open" ? OPEN : CLOSED, counts: { open: OPEN.length, closed: CLOSED.length } }));
});

describe("the lead's open threads", () => {
  it("shows the ones that wait on the user first, each with its link, and says what may be finished", async () => {
    show();
    const mine = await screen.findByRole("region", { name: "Waiting on you (1)" });
    expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(
      ["Waiting on you (1)", "Waiting on the lead (1)", "Waiting on something else (1)"]);
    expect(within(mine).getByRole("link", { name: "Idea 19: A calmer header" })).toHaveAttribute("href", "/projects/shop/ideas/19");
    expect(screen.getByRole("link", { name: "SHOP-12: Open the shop" })).toBeInTheDocument();
    expect(screen.getByTestId("lead-thread-2-may-be-finished")).toHaveTextContent("May be finished");
    expect(screen.queryByTestId("lead-thread-1-may-be-finished")).not.toBeInTheDocument();
    expect(screen.getByTestId("lead-thread-3-waits")).toHaveTextContent("Waits on: the printer's answer");
    expect(screen.getByRole("link", { name: "https://example.com/a" })).toHaveAttribute("target", "_blank");
    expect(screen.getByTestId("lead-thread-3-unread")).toHaveTextContent("The lead hasn't read your change yet");
    expect(screen.getByTestId("lead-thread-1-by")).toHaveTextContent("Opened by lead-2 for s,");
    expect(screen.getByTestId("lead-thread-1-close")).toHaveAccessibleDescription("Say which blue the header gets.");
    await expectNoAxeViolations(screen.getByTestId("lead-threads"));
  });

  it("keeps the closed ones behind one click, and opens one again", async () => {
    vi.mocked(api.reopenThread).mockResolvedValue(CLOSED[0]);
    const user = userEvent.setup();
    show();
    const row = await screen.findByRole("button", { name: /Closed threads \(1\)/ });
    expect(screen.queryByText("The logo's size.")).not.toBeInTheDocument();
    expect(api.listThreads).not.toHaveBeenCalledWith("closed");
    await user.click(row);
    expect(await screen.findByText("The logo's size.")).toBeInTheDocument();
    expect(screen.getByTestId("lead-thread-4-ending")).toHaveTextContent("How it ended: It stays as it is.");
    expect(screen.getByTestId("lead-thread-4-by")).toHaveTextContent("Closed by s,");
    await expectNoAxeViolations(screen.getByTestId("lead-threads"));
    vi.mocked(api.listThreads).mockClear();
    await user.click(screen.getByRole("button", { name: "Open again" }));
    expect(api.reopenThread).toHaveBeenCalledWith(4);
    await waitFor(() => expect(api.listThreads).toHaveBeenCalledWith("open"));
  });

  it("adds one, naming what else it waits on", async () => {
    vi.mocked(api.addThread).mockResolvedValue(thread({ id: 9 }));
    const user = userEvent.setup();
    show();
    await user.click(screen.getByRole("button", { name: "Add a thread" }));
    const dialog = screen.getByRole("dialog", { name: "Add a thread" });
    const save = within(dialog).getByRole("button", { name: "Add a thread" });
    expect(save).toBeDisabled();
    await user.type(within(dialog).getByLabelText(/What was agreed or promised/), "Ask for the photos.");
    await user.click(within(dialog).getByRole("combobox", { name: /Waits on/ }));
    await user.click(await screen.findByRole("option", { name: "Something else" }));
    expect(save).toBeDisabled();  // what else, not said yet
    await user.type(within(dialog).getByLabelText(/What it waits on/), "the photographer");
    await user.type(within(dialog).getByLabelText(/What it hangs on/), "SHOP-3");
    await expectNoAxeViolations(dialog);
    await user.click(save);
    expect(api.addThread).toHaveBeenCalledWith({ text: "Ask for the photos.", waits_on: "the photographer", ref: "SHOP-3" });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("changes one's words, and shows a refusal as the app said it, keeping what was typed", async () => {
    vi.mocked(api.editThread).mockRejectedValue(new ApiError(400, "no idea 99", { error: "no idea 99" }));
    const user = userEvent.setup();
    show();
    await user.click(await screen.findByTestId("lead-thread-1-edit"));
    const dialog = screen.getByRole("dialog", { name: "Edit the thread" });
    const text = within(dialog).getByLabelText(/What was agreed or promised/);
    expect(text).toHaveValue("Say which blue the header gets.");
    expect(within(dialog).getByRole("button", { name: "Save" })).toBeDisabled();
    await user.clear(text);
    await user.type(text, "Pick the blue.");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(api.editThread).toHaveBeenCalledWith(1, { text: "Pick the blue." });
    expect(await screen.findByTestId("lead-thread-form-refused")).toHaveTextContent("no idea 99");
    expect(text).toHaveValue("Pick the blue.");
  });

  it("sends only what the user changed, so what the lead changed meanwhile stays", async () => {
    let kept = thread({ id: 1, text: "Print 100 flyers.", waits_on: "lead" });
    vi.mocked(api.listThreads).mockImplementation(() => Promise.resolve({ threads: [kept], counts: { open: 1, closed: 0 } }));
    vi.mocked(api.editThread).mockImplementation((_id, fields) => Promise.resolve(kept = { ...kept, ...fields }));
    const user = userEvent.setup();
    show();
    await user.click(await screen.findByTestId("lead-thread-1-edit"));
    const dialog = screen.getByRole("dialog", { name: "Edit the thread" });
    kept = { ...kept, waits_on: "the printer" };  // the lead's, while the dialog is open
    const text = within(dialog).getByLabelText(/What was agreed or promised/);
    await user.clear(text);
    await user.type(text, "Print 500 flyers.");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.getByTestId("lead-thread-1-text")).toHaveTextContent("Print 500 flyers."));
    expect(screen.getByTestId("lead-thread-1-waits")).toHaveTextContent("Waits on: the printer");
    expect(api.editThread).toHaveBeenCalledWith(1, { text: "Print 500 flyers." });
  });

  it("closes one with how it ended", async () => {
    vi.mocked(api.closeThread).mockResolvedValue(CLOSED[0]);
    const user = userEvent.setup();
    show();
    await user.click(await screen.findByTestId("lead-thread-1-close"));
    const dialog = screen.getByRole("dialog", { name: "Close the thread" });
    expect(dialog).toHaveTextContent("Say which blue the header gets.");
    await user.type(within(dialog).getByLabelText(/How it ended/), "The dark one.");
    await user.click(within(dialog).getByRole("button", { name: "Close it" }));
    expect(api.closeThread).toHaveBeenCalledWith(1, "The dark one.");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("reads the list again when the lead changes it", async () => {
    installEventSource();
    show();
    await screen.findByTestId("lead-thread-1");
    const stream = await openEventStream();
    vi.mocked(api.listThreads).mockClear();
    stream.send(appEvent({ type: "lead_thread.opened" }));
    await waitFor(() => expect(api.listThreads).toHaveBeenCalledWith("open"));
  });

  it("says so when there is none, and when the list can't be read", async () => {
    vi.mocked(api.listThreads).mockResolvedValue({ threads: [], counts: { open: 0, closed: 0 } });
    const { unmount } = show();
    expect(await screen.findByText("No open threads.")).toBeInTheDocument();
    expect(screen.queryByTestId("lead-threads-closed")).not.toBeInTheDocument();
    unmount();
    vi.mocked(api.listThreads).mockRejectedValue(new Error("down"));
    show();
    expect(await screen.findByTestId("lead-threads-error")).toHaveTextContent("could not be loaded");
  });

  it("reads in Hebrew", async () => {
    await i18n.changeLanguage("he");
    show();
    expect(await screen.findByRole("region", { name: "מחכים לכם (1)" })).toBeInTheDocument();
    expect(screen.getByTestId("lead-thread-2-may-be-finished")).toHaveTextContent("אולי הסתיים");
    expect(screen.getByTestId("lead-thread-1-text")).toHaveAttribute("dir", "auto");
  });
});
