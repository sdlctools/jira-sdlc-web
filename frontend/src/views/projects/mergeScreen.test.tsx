import { describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import i18n from "../../i18n";
import type { MergeFile, MergeScreen } from "../../api/types";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()),
  getMergeScreen: vi.fn(),
  mergeScreenAction: vi.fn(),
  getMergeFile: vi.fn(),
  saveMergeFile: vi.fn(),
  refreshConflicts: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as workspace from "../../api/workspace";
import { mergeConflicts, resolution } from "../../test/mergeConflicts";

const PATH = "/projects/cta/instances/1/merge";
const MARKED = "one\n<<<<<<< HEAD\nours line\n=======\ntheirs line\n>>>>>>> origin/development\nend\n";
const session = resolution({ id: 7, status: "resolving", by: "hand", started_by: "s", resolver_run: null, screen: true });

const state = (over: Partial<MergeScreen> = {}): MergeScreen => ({
  issue_key: "CTA-1", branch: "feature/CTA-1-a", worktree: "/w/worktree-CTA-1", session: null, read_only: "",
  refusal: "", repos: [], unresolved: 0, can_save: false, pushed: false, error: "",
  merge: mergeConflicts({ paused: true, conflict: true, reason: "conflicts with origin/development in the root: a.txt bin.dat" }),
  ...over,
});
const files = (aResolved = false): MergeScreen["repos"] => [{
  repo: ".", base: "development", merging: true, waiting: false, committed: "",
  files: [
    { path: "a.txt", kind: "text", reason: "", resolved: aResolved },
    { path: "bin.dat", kind: "binary", reason: "a binary file: resolve it in the worktree", resolved: false },
  ],
}];
const open = (aResolved = false) => state({ session, repos: files(aResolved), unresolved: aResolved ? 1 : 2 });
const textFile: MergeFile = {
  repo: ".", path: "a.txt", kind: "text", reason: "", resolved: false, base: "one\nshared\nend\n", ours: "one\nours line\nend\n",
  theirs: "one\ntheirs line\nend\n", result: MARKED, labels: { ours: "feature/CTA-1-a", theirs: "origin/development" },
};
const binFile: MergeFile = { ...textFile, path: "bin.dat", kind: "binary", reason: "a binary file: resolve it in the worktree", base: null, ours: null, theirs: null, result: null };

function setUp(staff = true, first: MergeScreen = state()) {
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, own: null });
  vi.mocked(workspace.getMergeScreen).mockResolvedValue(first);
  vi.mocked(workspace.getMergeFile).mockImplementation(async (_s, _i, _r, path) => (path === "a.txt" ? textFile : binFile));
}

describe("the three-way merge screen (JSW-34)", () => {
  it("starts the merge, shows a file's three sides and its result, takes a hunk and saves the file", async () => {
    setUp();
    vi.mocked(workspace.mergeScreenAction).mockResolvedValue(open());
    vi.mocked(workspace.saveMergeFile).mockResolvedValue(open(true));
    renderApp(PATH);
    expect(await screen.findByRole("heading", { level: 1, name: "Resolve CTA-1's merge conflict" })).toBeInTheDocument();
    await waitFor(() => expect(document.title).toContain("CTA-1"));
    expect(screen.getByTestId("merge-screen-reason")).toHaveTextContent("a.txt bin.dat");
    await userEvent.click(screen.getByRole("button", { name: "Start the merge" }));
    expect(workspace.mergeScreenAction).toHaveBeenCalledWith("cta", 1, "open");

    const nav = await screen.findByRole("navigation", { name: "Conflicted files" });
    expect(within(nav).getByRole("button", { name: /a\.txt/ })).toHaveAttribute("aria-current", "true");
    expect(await screen.findByRole("textbox", { name: "Base (the common ancestor)" })).toHaveValue("one\nshared\nend\n");
    const ours = screen.getByRole("textbox", { name: "Ours: feature/CTA-1-a" });
    expect(ours).toHaveAttribute("readonly");
    expect(ours).toHaveAttribute("dir", "ltr");
    expect(screen.getByRole("textbox", { name: "Theirs: origin/development" })).toHaveValue("one\ntheirs line\nend\n");
    const result = screen.getByRole("textbox", { name: "Result" });
    expect(result).toHaveValue(MARKED);
    expect(screen.getByTestId("merge-file-hunk-count")).toHaveTextContent("Hunk 1 of 1, line 2");
    expect(screen.getByRole("button", { name: "Save this file" })).toBeDisabled(); // a hunk is left
    expect(screen.getByRole("button", { name: "Save the merge and push" })).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: "Take both" }));
    expect(result).toHaveValue("one\nours line\ntheirs line\nend\n");
    expect(screen.getByTestId("merge-file-hunk-count")).toHaveTextContent("No conflict hunks left.");
    expect(within(nav).getByRole("button", { name: /a\.txt/ })).toHaveTextContent("edited");
    expect(screen.getByTestId("merge-screen-save-hint")).toHaveTextContent("Save each edited file first.");
    await expectNoAxeViolations(screen.getByTestId("merge-screen"));

    await userEvent.click(screen.getByRole("button", { name: "Save this file" }));
    expect(workspace.saveMergeFile).toHaveBeenCalledWith("cta", 1, ".", "a.txt", "one\nours line\ntheirs line\nend\n");
    // The next file to resolve: binary, so the screen says why and where.
    expect(await screen.findByTestId("merge-file-not-text")).toHaveTextContent("a binary file: resolve it in the worktree");
    expect(within(nav).getByRole("button", { name: /a\.txt/ })).toHaveTextContent("resolved");
  });

  it("works from the keyboard: hunks, takes, files and saving", async () => {
    const two = "<<<<<<< HEAD\na\n=======\nb\n>>>>>>> t\nmid\n<<<<<<< HEAD\nc\n=======\nd\n>>>>>>> t\n";
    setUp(true, open());
    vi.mocked(workspace.getMergeFile).mockImplementation(async (_s, _i, _r, path) => (path === "a.txt" ? { ...textFile, result: two } : binFile));
    vi.mocked(workspace.saveMergeFile).mockResolvedValue(open(true));
    const user = userEvent.setup();
    renderApp(PATH);
    const result = (await screen.findByRole("textbox", { name: "Result" })) as HTMLTextAreaElement;
    result.focus();
    result.setSelectionRange(0, 0);
    await user.keyboard("{Alt>}{ArrowDown}{/Alt}"); // the next hunk after the caret: the second
    expect(result.selectionStart).toBe(two.indexOf("<<<<<<< HEAD\nc"));
    expect(screen.getByTestId("merge-file-hunk-count")).toHaveTextContent("Hunk 2 of 2");
    await user.keyboard("{Alt>}2{/Alt}"); // theirs, for the hunk the caret is in
    expect(result).toHaveValue("<<<<<<< HEAD\na\n=======\nb\n>>>>>>> t\nmid\nd\n");
    result.setSelectionRange(0, 0);
    await user.keyboard("{Alt>}1{/Alt}"); // ours, for the first
    expect(result).toHaveValue("a\nmid\nd\n");
    await user.keyboard("{Control>}s{/Control}");
    expect(workspace.saveMergeFile).toHaveBeenCalledWith("cta", 1, ".", "a.txt", "a\nmid\nd\n");
    expect(await screen.findByTestId("merge-file-not-text")).toBeInTheDocument(); // saved: on to the next one left
  });

  it("moves to the next file with Alt+PageDown, and keeps the edits of the one it left", async () => {
    setUp(true, open());
    const user = userEvent.setup();
    renderApp(PATH);
    const result = await screen.findByRole("textbox", { name: "Result" });
    await user.click(screen.getByRole("button", { name: "Take ours" }));
    result.focus();
    await user.keyboard("{Alt>}{PageDown}{/Alt}");
    expect(await screen.findByTestId("merge-file-not-text")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /a\.txt/ }));
    expect(await screen.findByRole("textbox", { name: "Result" })).toHaveValue("one\nours line\nend\n");
  });

  it("saves and pushes the merge, then says its review runs; abandons through a confirm", async () => {
    setUp(true, state({ session, repos: [{ ...files(true)[0], files: [{ path: "a.txt", kind: "text", reason: "", resolved: true }] }], can_save: true }));
    const reviewing = resolution({ id: 7, status: "reviewing", by: "hand", started_by: "s", resolver_run: null, screen: true, pushed: true,
                                   review_run: { id: 90, status: "queued", outcome: "", marker: "", error: "" } });
    vi.mocked(workspace.mergeScreenAction).mockResolvedValue(state({ merge: mergeConflicts({ resolution: reviewing }) }));
    renderApp(PATH);
    await userEvent.click(await screen.findByRole("button", { name: "Save the merge and push" }));
    expect(workspace.mergeScreenAction).toHaveBeenCalledWith("cta", 1, "save");
    expect(await screen.findByTestId("merge-screen-done")).toHaveTextContent("The resolution review is queued (run 90)");
    expect(screen.getByRole("link", { name: "Back to the issue" })).toHaveAttribute("href", "/issues/CTA-1/landing");
  });

  it("abandons through a confirm, and shows a refusal with the state it came with", async () => {
    setUp(true, open());
    vi.mocked(workspace.mergeScreenAction).mockRejectedValue(
      new ApiError(409, "git merge --abort failed", { error: "app: git merge --abort failed", state: open() }));
    renderApp(PATH);
    await userEvent.click(await screen.findByRole("button", { name: "Abandon the merge" }));
    const dialog = await screen.findByRole("dialog", { name: "Abandon this merge?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Abandon the merge" }));
    expect(workspace.mergeScreenAction).toHaveBeenCalledWith("cta", 1, "abandon");
    expect(await screen.findByTestId("merge-screen-refused")).toHaveTextContent("app: git merge --abort failed");
  });

  it("reads the gate again after a push it wasn't read after, or merges the base again", async () => {
    const pushed = state({ session: { ...session, pushed: true }, pushed: true, error: "pushed, but the gate couldn't be read: timed out",
                           repos: [{ ...files(true)[0], merging: false, committed: "3ee4fcd0", files: [{ path: "a.txt", kind: "text", reason: "", resolved: true }] }] });
    setUp(true, pushed);
    const reviewing = resolution({ id: 7, status: "reviewing", by: "hand", started_by: "s", resolver_run: null, screen: true, pushed: true,
                                   review_run: { id: 91, status: "queued", outcome: "", marker: "", error: "" } });
    vi.mocked(workspace.refreshConflicts).mockResolvedValue({ merge: mergeConflicts({ resolution: reviewing }), gate: { phase: "review", reason: "", read_at: null } });
    renderApp(PATH);
    expect(await screen.findByTestId("merge-screen-error")).toHaveTextContent("the gate couldn't be read");
    expect(screen.getByRole("button", { name: "Merge the base again" })).toBeEnabled();
    expect(screen.getByTestId("merge-screen-repo-.")).toHaveTextContent("Merge committed: 3ee4fcd");
    vi.mocked(workspace.getMergeScreen).mockResolvedValue(state({ merge: mergeConflicts({ resolution: reviewing }) }));
    await userEvent.click(screen.getByRole("button", { name: "Read the gate again" }));
    expect(workspace.refreshConflicts).toHaveBeenCalledWith("cta", 1);
    expect(await screen.findByTestId("merge-screen-done")).toHaveTextContent("run 91");
  });

  it("offers nothing without staff, and says why it can't start now", async () => {
    setUp(false, state({ refusal: "a jira-task-executor run is running in this worktree (run 61)" }));
    renderApp(PATH);
    expect(await screen.findByRole("button", { name: "Start the merge" })).toBeDisabled();
    expect(screen.getByTestId("merge-screen-refusal")).toHaveTextContent("run 61");
  });

  it("reads right to left in Hebrew, the code left to right", async () => {
    await i18n.changeLanguage("he");
    setUp(true, open());
    renderApp(PATH);
    expect(await screen.findByRole("heading", { level: 1, name: "פתרון התנגשות המיזוג של CTA-1" })).toBeInTheDocument();
    expect(document.documentElement).toHaveAttribute("dir", "rtl");
    const result = await screen.findByRole("textbox", { name: "התוצאה" });
    expect(result).toHaveAttribute("dir", "ltr");
    expect(screen.getByRole("textbox", { name: "שלנו: feature/CTA-1-a" })).toHaveAttribute("dir", "ltr");
    expect(screen.getByRole("button", { name: "לקחת את שניהם" })).toBeEnabled();
    await expectNoAxeViolations(screen.getByTestId("merge-screen"));
  });
});
