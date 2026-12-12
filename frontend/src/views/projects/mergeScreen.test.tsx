import { describe, expect, it, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { EditorView } from "@codemirror/view";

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
import { appEvent, installEventSource, openEventStream } from "../../test/eventSource";
import { mergeConflicts, resolution } from "../../test/mergeConflicts";

const PATH = "/projects/cta/instances/1/merge";

/** The CodeMirror editor a textbox (its content element) belongs to. */
const editorOf = (box: HTMLElement): EditorView => {
  const view = EditorView.findFromDOM(box.closest(".cm-editor") as HTMLElement);
  if (view === null) throw new Error("not a CodeMirror editor");
  return view;
};
const textOf = (box: HTMLElement) => editorOf(box).state.doc.toString();
/** Put the caret at `pos` in the editor, focused. */
const caretAt = (box: HTMLElement, pos: number) => {
  const view = editorOf(box);
  view.focus();
  view.dispatch({ selection: { anchor: pos } });
};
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
  worktree: "/w/worktree-CTA-1", commands: [],
};
const IN_WT = "cd /w/worktree-CTA-1 && ";
const binFile: MergeFile = {
  ...textFile, path: "bin.dat", kind: "binary", reason: "a binary file: resolve it in the worktree", base: null, ours: null, theirs: null, result: null,
  commands: [
    { choice: "ours", command: `${IN_WT}git checkout --ours -- bin.dat && git add -- bin.dat` },
    { choice: "theirs", command: `${IN_WT}git checkout --theirs -- bin.dat && git add -- bin.dat` },
  ],
};

function setUp(staff = true, first: MergeScreen = state()) {
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });
  vi.mocked(workspace.getMergeScreen).mockResolvedValue(first);
  vi.mocked(workspace.getMergeFile).mockImplementation(async (_s, _i, _r, path) => (path === "a.txt" ? textFile : binFile));
}

describe("the three-way merge screen (JSW-34)", () => {
  it("follows its instance's and its issue's resolution events: a session abandoned elsewhere shows here (JSW-67)", async () => {
    installEventSource();
    setUp(true, open());
    vi.mocked(workspace.getMergeScreen).mockClear();
    renderApp(PATH);
    expect(await screen.findByRole("navigation", { name: "Conflicted files" })).toBeInTheDocument();
    const stream = openEventStream();
    const reads = vi.mocked(workspace.getMergeScreen).mock.calls.length;
    // Another instance's, another issue's resolution, and a run's heartbeat: nothing to read.
    stream.send(appEvent({ type: "instance.state", project_slug: "cta", subject_type: "Instance", subject_id: 2, issue_key: "CTA-2" }));
    stream.send(appEvent({ type: "resolution.finished", project_slug: "cta", subject_type: "Resolution", subject_id: 9, issue_key: "CTA-2" }));
    stream.send(appEvent({ type: "run.activity", project_slug: "cta", subject_type: "Run", subject_id: 60, issue_key: "CTA-1" }));
    await act(async () => undefined);
    expect(workspace.getMergeScreen).toHaveBeenCalledTimes(reads);
    // Its session abandoned in another tab: read again, and the screen says so.
    const gone = resolution({ id: 7, status: "abandoned", by: "hand", screen: true, resolver_run: null, error: "abandoned by bo" });
    vi.mocked(workspace.getMergeScreen).mockResolvedValue(state({ merge: mergeConflicts({ paused: true, conflict: true, resolution: gone }) }));
    stream.send(appEvent({ type: "resolution.finished", project_slug: "cta", subject_type: "Resolution", subject_id: 7, issue_key: "CTA-1", payload: { status: "abandoned" } }));
    expect(await screen.findByTestId("merge-screen-abandoned")).toHaveTextContent("abandoned by bo");
    expect(workspace.getMergeScreen).toHaveBeenCalledTimes(reads + 1);
    // Its instance's own event: read again too.
    stream.send(appEvent({ type: "instance.state", project_slug: "cta", subject_type: "Instance", subject_id: 1, issue_key: "CTA-1" }));
    await waitFor(() => expect(workspace.getMergeScreen).toHaveBeenCalledTimes(reads + 2));
  });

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
    expect(textOf(await screen.findByRole("textbox", { name: "Base (the common ancestor)" }))).toBe("one\nshared\nend\n");
    const ours = screen.getByRole("textbox", { name: "Ours: feature/CTA-1-a" });
    expect(ours).toHaveAttribute("aria-readonly", "true");
    expect(ours).toHaveAttribute("dir", "ltr");
    expect(textOf(screen.getByRole("textbox", { name: "Theirs: origin/development" }))).toBe("one\ntheirs line\nend\n");
    const result = screen.getByRole("textbox", { name: "Result" });
    expect(result).not.toHaveAttribute("aria-readonly", "true");
    expect(result).toHaveAccessibleDescription(/Ctrl\+Alt\+1 take ours/);
    expect(textOf(result)).toBe(MARKED);
    expect(screen.getByTestId("merge-file-hunk-count")).toHaveTextContent("Hunk 1 of 1, line 2");
    expect(screen.getByRole("button", { name: "Save this file" })).toBeDisabled(); // a hunk is left
    expect(screen.getByRole("button", { name: "Save the merge and push" })).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: "Take both" }));
    expect(textOf(result)).toBe("one\nours line\ntheirs line\nend\n");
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
    const result = await screen.findByRole("textbox", { name: "Result" });
    caretAt(result, 0);
    await user.keyboard("{Alt>}{ArrowDown}{/Alt}"); // the next hunk after the caret: the second (not CodeMirror's line move)
    const second = two.indexOf("<<<<<<< HEAD\nc");
    expect(editorOf(result).state.selection.main).toMatchObject({ from: second, to: two.length });
    expect(screen.getByTestId("merge-file-hunk-count")).toHaveTextContent("Hunk 2 of 2");
    await user.keyboard("{Alt>}{ArrowUp}{/Alt}"); // and back to the first
    expect(editorOf(result).state.selection.main.from).toBe(0);
    await user.keyboard("{Alt>}{ArrowDown}{/Alt}");
    await user.keyboard("{Alt>}2{/Alt}"); // Alt+digit is the browser's (a tab on Linux): the screen leaves it alone
    expect(textOf(result)).toBe(two);
    await user.keyboard("{Control>}{Alt>}2{/Alt}{/Control}"); // theirs, for the hunk the caret is in
    expect(textOf(result)).toBe("<<<<<<< HEAD\na\n=======\nb\n>>>>>>> t\nmid\nd\n");
    caretAt(result, 0);
    await user.keyboard("{Control>}{Alt>}1{/Alt}{/Control}"); // ours, for the first
    expect(textOf(result)).toBe("a\nmid\nd\n");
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
    editorOf(result).focus();
    await user.keyboard("{Alt>}{PageDown}{/Alt}");
    expect(await screen.findByTestId("merge-file-not-text")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /a\.txt/ }));
    expect(textOf(await screen.findByRole("textbox", { name: "Result" }))).toBe("one\nours line\nend\n");
  });

  it("undoes a take in the editor, and takes an edit made in it as the file's draft", async () => {
    setUp(true, open());
    vi.mocked(workspace.saveMergeFile).mockResolvedValue(open(true));
    const user = userEvent.setup();
    renderApp(PATH);
    const result = await screen.findByRole("textbox", { name: "Result" });
    await user.click(screen.getByRole("button", { name: "Take theirs" }));
    expect(textOf(result)).toBe("one\ntheirs line\nend\n");
    expect(screen.getByRole("button", { name: "Save this file" })).toBeEnabled();
    await user.keyboard("{Control>}z{/Control}"); // CodeMirror's undo: the take was one change
    expect(textOf(result)).toBe(MARKED);
    expect(screen.getByTestId("merge-file-hunk-count")).toHaveTextContent("Hunk 1 of 1");
    expect(screen.getByRole("button", { name: "Save this file" })).toBeDisabled();
    await user.keyboard("{Control>}{Shift>}z{/Shift}{/Control}"); // and redo
    expect(textOf(result)).toBe("one\ntheirs line\nend\n");
    // An edit of the user's own, as CodeMirror makes it from typing: the draft the file is saved with.
    const view = editorOf(result);
    view.dispatch({ changes: { from: view.state.doc.length, insert: "added\n" }, userEvent: "input.type" });
    expect(within(screen.getByRole("navigation", { name: "Conflicted files" })).getByRole("button", { name: /a\.txt/ })).toHaveTextContent("edited");
    await user.click(screen.getByRole("button", { name: "Save this file" }));
    expect(workspace.saveMergeFile).toHaveBeenCalledWith("cta", 1, ".", "a.txt", "one\ntheirs line\nend\nadded\n");
  });

  it("keeps a take an undo step of its own, apart from typing right after it", async () => {
    setUp(true, open());
    const user = userEvent.setup();
    renderApp(PATH);
    const result = await screen.findByRole("textbox", { name: "Result" });
    await user.click(screen.getByRole("button", { name: "Take ours" }));
    const view = editorOf(result);
    // Typed at once where the take ended: CodeMirror would join adjacent typing to the change before it.
    view.dispatch({ changes: { from: "one\nours line".length, insert: "!" }, userEvent: "input.type" });
    expect(textOf(result)).toBe("one\nours line!\nend\n");
    await user.keyboard("{Control>}z{/Control}");
    expect(textOf(result)).toBe("one\nours line\nend\n");
    await user.keyboard("{Control>}z{/Control}");
    expect(textOf(result)).toBe(MARKED);
  });

  it("marks the lines that differ from the base, in the sides and in the result, and searches with Ctrl+F", async () => {
    setUp(true, open());
    const user = userEvent.setup();
    renderApp(PATH);
    const result = await screen.findByRole("textbox", { name: "Result" });
    const marked = (box: HTMLElement) => [...box.querySelectorAll(".cm-line")].map((line) => line.getAttribute("data-mark") ?? "");
    expect(marked(screen.getByRole("textbox", { name: "Base (the common ancestor)" }))).toEqual(["", "", "", ""]);
    expect(marked(screen.getByRole("textbox", { name: "Ours: feature/CTA-1-a" }))).toEqual(["", "changed", "", ""]);
    expect(marked(result)).toEqual(["", "changed", "changed", "changed", "changed", "changed", "", ""]);
    expect(screen.getByTestId("merge-file-marks")).toHaveTextContent("differ from the base");
    expect(screen.getByTestId("merge-file-result").querySelector(".cm-lineNumbers")).toHaveTextContent("12345678");
    await user.click(screen.getByRole("button", { name: "Take ours" })); // follows the edit
    expect(marked(result)).toEqual(["", "changed", "", ""]);
    caretAt(result, 0);
    await user.keyboard("{Control>}f{/Control}");
    expect(await within(screen.getByTestId("merge-file-result")).findByRole("textbox", { name: "Find" })).toBeInTheDocument();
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

  it("says what an abandon kept: a repo whose merge a push put on origin already (F4)", async () => {
    setUp(true, open());
    const error = "abandoned on the merge screen by s; kept app at 3ee4fcd0aa11, not reset: on origin/feature/CTA-1-a already (the save's push stopped after it)";
    const abandoned = resolution({ id: 7, status: "abandoned", by: "hand", started_by: "s", resolver_run: null, screen: true, error });
    vi.mocked(workspace.mergeScreenAction).mockResolvedValue(
      state({ merge: mergeConflicts({ paused: true, conflict: true, reason: "conflicts with origin/development in the root: a.txt", resolution: abandoned }) }));
    renderApp(PATH);
    await userEvent.click(await screen.findByRole("button", { name: "Abandon the merge" }));
    const dialog = await screen.findByRole("dialog", { name: "Abandon this merge?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Abandon the merge" }));
    const note = await screen.findByTestId("merge-screen-abandoned");
    expect(note).toHaveTextContent("The last merge was abandoned");
    expect(note).toHaveTextContent("kept app at 3ee4fcd0aa11, not reset");
    expect(await screen.findByRole("button", { name: "Start the merge" })).toBeEnabled(); // once the dialog has closed
    await expectNoAxeViolations(screen.getByTestId("merge-screen"));
  });

  it("reads the story machine again after a push it wasn't read after, or merges the base again", async () => {
    const pushed = state({ session: { ...session, pushed: true }, pushed: true, error: "pushed, but the machine couldn't be read: timed out",
                           repos: [{ ...files(true)[0], merging: false, committed: "3ee4fcd0", files: [{ path: "a.txt", kind: "text", reason: "", resolved: true }] }] });
    setUp(true, pushed);
    const reviewing = resolution({ id: 7, status: "reviewing", by: "hand", started_by: "s", resolver_run: null, screen: true, pushed: true,
                                   review_run: { id: 91, status: "queued", outcome: "", marker: "", error: "" } });
    vi.mocked(workspace.refreshConflicts).mockResolvedValue({ merge: mergeConflicts({ resolution: reviewing }), machine: null });
    renderApp(PATH);
    expect(await screen.findByTestId("merge-screen-error")).toHaveTextContent("the machine couldn't be read");
    expect(screen.getByRole("button", { name: "Merge the base again" })).toBeEnabled();
    expect(screen.getByTestId("merge-screen-repo-.")).toHaveTextContent("Merge committed: 3ee4fcd");
    vi.mocked(workspace.getMergeScreen).mockResolvedValue(state({ merge: mergeConflicts({ resolution: reviewing }) }));
    await userEvent.click(screen.getByRole("button", { name: "Read the story machine again" }));
    expect(workspace.refreshConflicts).toHaveBeenCalledWith("cta", 1);
    expect(await screen.findByTestId("merge-screen-done")).toHaveTextContent("run 91");
  });

  it("offers nothing without staff, and says why it can't start now", async () => {
    setUp(false, state({ refusal: "a jira-task-executor run is running in this worktree (run 61)" }));
    renderApp(PATH);
    expect(await screen.findByRole("button", { name: "Start the merge" })).toBeDisabled();
    expect(screen.getByTestId("merge-screen-refusal")).toHaveTextContent("run 61");
  });

  it("shows an open merge read only without staff: the result can't be edited or taken from", async () => {
    setUp(false, open());
    renderApp(PATH);
    const result = await screen.findByRole("textbox", { name: "Result" });
    expect(result).toHaveAttribute("aria-readonly", "true");
    expect(screen.getByRole("button", { name: "Take ours" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Next hunk" })).toBeEnabled();
  });

  it("shows a file of a repo whose merge is committed read only, while the next member's merge is open", async () => {
    // app saved (committed, not pushed), lib conflicts next: app's file can't change any more (the server refuses it).
    const app = { repo: "app", base: "development", merging: false, waiting: false, committed: "3ee4fcd0",
                  files: [{ path: "a.txt", kind: "text" as const, reason: "", resolved: true }] };
    const lib = { ...app, repo: "lib", merging: true, committed: "", files: [{ path: "a.txt", kind: "text" as const, reason: "", resolved: false }] };
    setUp(true, state({ session, repos: [app, lib], unresolved: 1 }));
    vi.mocked(workspace.getMergeFile).mockImplementation(async (_s, _i, repo) =>
      repo === "app" ? { ...textFile, repo, resolved: true, result: "one\nboth\nend\n" } : { ...textFile, repo });
    renderApp(PATH);
    const nav = await screen.findByRole("navigation", { name: "Conflicted files" });
    expect(textOf(await screen.findByRole("textbox", { name: "Result" }))).toBe(MARKED); // lib's, the one to resolve
    expect(screen.queryByTestId("merge-file-committed")).not.toBeInTheDocument();
    await userEvent.click(within(nav).getAllByRole("button", { name: /a\.txt/ })[0]); // app's, listed first
    await waitFor(() => expect(textOf(screen.getByRole("textbox", { name: "Result" }))).toBe("one\nboth\nend\n"));
    expect(screen.getByRole("textbox", { name: "Result" })).toHaveAttribute("aria-readonly", "true");
    expect(screen.getByTestId("merge-file-committed")).toHaveTextContent("committed already");
    expect(screen.getByRole("button", { name: "Save this file" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Take ours" })).toBeDisabled();
  });

  it("reads right to left in Hebrew, the code left to right", async () => {
    await i18n.changeLanguage("he");
    setUp(true, open());
    renderApp(PATH);
    expect(await screen.findByRole("heading", { level: 1, name: "פתרון התנגשות המיזוג של CTA-1" })).toBeInTheDocument();
    expect(document.documentElement).toHaveAttribute("dir", "rtl");
    const result = await screen.findByRole("textbox", { name: "התוצאה" });
    expect(result).toHaveAttribute("dir", "ltr");
    expect(result.closest(".cm-editor")).toHaveAttribute("dir", "ltr");
    expect(screen.getByTestId("merge-file-result")).toHaveAttribute("dir", "ltr");
    // CodeMirror's own words from the Hebrew catalog: its search panel.
    caretAt(result, 0);
    await userEvent.keyboard("{Control>}f{/Control}");
    expect(await within(screen.getByTestId("merge-file-result")).findByRole("textbox", { name: "חיפוש" })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "שלנו: feature/CTA-1-a" })).toHaveAttribute("dir", "ltr");
    expect(screen.getByRole("button", { name: "לקחת את שניהם" })).toBeEnabled();
    await expectNoAxeViolations(screen.getByTestId("merge-screen"));
  });

  describe("a file the screen can't edit: the commands that resolve it in the worktree", () => {
    const one = (file: Pick<MergeFile, "path" | "kind" | "reason">) =>
      state({ session, unresolved: 1, repos: [{ repo: ".", base: "development", merging: true, waiting: false, committed: "", files: [{ ...file, resolved: false }] }] });
    const show = (file: MergeFile) => {
      setUp(true, one(file));
      vi.mocked(workspace.getMergeFile).mockResolvedValue(file);
      renderApp(PATH);
    };

    it("a binary file: the repo's folder, keep ours or theirs to copy, then Refresh reads it resolved", async () => {
      show(binFile);
      const user = userEvent.setup();
      const panel = await screen.findByTestId("merge-file");
      expect(within(panel).getByTestId("merge-file-not-text")).toHaveTextContent("a binary file: resolve it in the worktree");
      const folder = within(panel).getByRole("textbox", { name: "The repo's folder in the worktree" });
      expect(folder).toHaveValue("/w/worktree-CTA-1");
      expect(folder).toHaveAttribute("dir", "ltr");
      const ours = within(panel).getByRole("textbox", { name: "Keep ours (feature/CTA-1-a)" });
      expect(ours).toHaveValue("cd /w/worktree-CTA-1 && git checkout --ours -- bin.dat && git add -- bin.dat");
      expect(ours).toHaveAttribute("dir", "ltr");
      expect(within(panel).getByRole("textbox", { name: "Keep theirs (origin/development)" })).toHaveValue(
        "cd /w/worktree-CTA-1 && git checkout --theirs -- bin.dat && git add -- bin.dat");
      await expectNoAxeViolations(screen.getByTestId("merge-screen"));

      await user.click(within(panel).getByRole("button", { name: "Copy: Keep theirs (origin/development)" }));
      expect(await navigator.clipboard.readText()).toBe("cd /w/worktree-CTA-1 && git checkout --theirs -- bin.dat && git add -- bin.dat");
      expect(within(panel).getByTestId("merge-file-command-theirs-copy-state")).toHaveTextContent("Copied.");

      // Run in a terminal; the panel's Refresh reads the screen and the file again, no reload.
      const resolved = state({ ...one(binFile), unresolved: 0, can_save: true,
        repos: [{ ...one(binFile).repos[0], files: [{ path: "bin.dat", kind: "binary", reason: binFile.reason, resolved: true }] }] });
      vi.mocked(workspace.getMergeScreen).mockResolvedValue(resolved);
      vi.mocked(workspace.getMergeFile).mockResolvedValue({ ...binFile, resolved: true, commands: [] });
      vi.mocked(workspace.getMergeScreen).mockClear();
      vi.mocked(workspace.getMergeFile).mockClear();
      await user.click(within(panel).getByRole("button", { name: "Refresh" }));
      expect(await screen.findByText("Resolved in the worktree.")).toBeInTheDocument();
      expect(screen.queryByTestId("merge-file-commands")).not.toBeInTheDocument();
      const nav = screen.getByRole("navigation", { name: "Conflicted files" });
      expect(within(nav).getByRole("button", { name: /bin\.dat/ })).toHaveTextContent("resolved");
      expect(screen.getByRole("button", { name: "Save the merge and push" })).toBeEnabled();
      expect(workspace.getMergeScreen).toHaveBeenCalledTimes(1);
      expect(workspace.getMergeFile).toHaveBeenCalledTimes(1);
    });

    it("the screen's own Refresh reads the shown file again too", async () => {
      show(binFile);
      await screen.findByTestId("merge-file-commands");
      vi.mocked(workspace.getMergeFile).mockResolvedValue({ ...binFile, resolved: true, commands: [] });
      await userEvent.click(screen.getByTestId("merge-screen-refresh"));
      expect(await screen.findByText("Resolved in the worktree.")).toBeInTheDocument();
    });

    it("a file deleted on one side: keep it, as the side that changed it, or delete it", async () => {
      show({ ...binFile, path: "gone.txt", kind: "deleted", reason: "deleted on one side and changed on the other", commands: [
        { choice: "keep", side: "ours", command: `${IN_WT}git add -- gone.txt` },
        { choice: "delete", command: `${IN_WT}git rm -q -- gone.txt` },
      ] });
      const panel = await screen.findByTestId("merge-file");
      expect(await within(panel).findByRole("textbox", { name: "Keep the file, as feature/CTA-1-a changed it" })).toHaveValue(`${IN_WT}git add -- gone.txt`);
      expect(within(panel).getByRole("textbox", { name: "Delete it" })).toHaveValue(`${IN_WT}git rm -q -- gone.txt`);
    });

    it("a member pointer: take ours or theirs, each naming its pointer; a symlink and a too-large file: ours or theirs", async () => {
      const sha = (c: string) => c.repeat(40);
      show({ ...binFile, path: "lib", kind: "gitlink", reason: "a member pointer", commands: [
        { choice: "ours", pointer: sha("a"), command: `${IN_WT}git update-index --cacheinfo 160000 ${sha("a")} lib` },
        { choice: "theirs", pointer: sha("b"), command: `${IN_WT}git update-index --cacheinfo 160000 ${sha("b")} lib` },
      ] });
      const panel = await screen.findByTestId("merge-file");
      expect(await within(panel).findByRole("textbox", { name: "Take ours: the pointer aaaaaaaaaaaa (feature/CTA-1-a)" }))
        .toHaveValue(`${IN_WT}git update-index --cacheinfo 160000 ${sha("a")} lib`);
      expect(within(panel).getByRole("textbox", { name: "Take theirs: the pointer bbbbbbbbbbbb (origin/development)" })).toBeInTheDocument();
    });

    it.each([["symlink", "A symbolic link"], ["too-large", "Too large to show"]] as const)("a %s: keep ours or theirs", async (kind, title) => {
      show({ ...binFile, path: "x", kind, reason: "resolve it in the worktree" });
      const panel = await screen.findByTestId("merge-file");
      expect(await within(panel).findByText(title)).toBeInTheDocument();
      expect(within(panel).getByRole("textbox", { name: "Keep ours (feature/CTA-1-a)" })).toBeInTheDocument();
      expect(within(panel).getByRole("textbox", { name: "Keep theirs (origin/development)" })).toBeInTheDocument();
    });

    it("in Hebrew: the choices in Hebrew, the commands and the folder left to right", async () => {
      await i18n.changeLanguage("he");
      show(binFile);
      const panel = await screen.findByTestId("merge-file");
      expect(await within(panel).findByText("הריצו אחת מהפקודות האלה בטרמינל, ואז רעננו: הקובץ יופיע כפתור.")).toBeInTheDocument();
      expect(within(panel).getByRole("textbox", { name: "תיקיית המאגר בעץ העבודה" })).toHaveAttribute("dir", "ltr");
      const ours = within(panel).getByRole("textbox", { name: "להשאיר את שלנו (feature/CTA-1-a)" });
      expect(ours).toHaveAttribute("dir", "ltr");
      expect(within(panel).getByRole("button", { name: "העתקה: להשאיר את שלהם (origin/development)" })).toBeInTheDocument();
      expect(within(panel).getByRole("button", { name: "רענון" })).toBeInTheDocument();
      await expectNoAxeViolations(screen.getByTestId("merge-screen"));
    });
  });
});
