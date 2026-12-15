import { describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";
import { ApiError } from "../../api/client";
import type { Story, StoryFeature } from "../../api/stories";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/stories", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/stories")>()),
  getStory: vi.fn(), readStory: vi.fn(), editStoryEdge: vi.fn(), startFeature: vi.fn(), cutStory: vi.fn(), landStory: vi.fn(),
  storyCommand: vi.fn(),
}));
vi.mock("../../api/grants", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/grants")>()),
  setGrant: vi.fn(),
}));

import * as authApi from "../../api/auth";
import * as grantsApi from "../../api/grants";
import * as api from "../../api/stories";

const signIn = (staff: boolean) =>
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });

const feature = (key: string, state: StoryFeature["state"], summary: string, depends_on: string[] = []): StoryFeature => ({
  key, summary, status: "In Progress", depends_on, state, reason: state === "blocked" ? `by ${depends_on.join(" ")}` : "",
  kind: "feature", action: state === "ready" ? "cut" : "-", who: state === "ready" ? "script" : "-", code: "-",
  by: state === "blocked" ? depends_on : [],
  instance: null, run: null, landing: null, starting: null, startable: state === "ready",
});

const story = (over: Partial<Story> = {}): Story => ({
  key: "JSW-10", summary: "The story", status: "In Progress", project: "jsw", branch: "feature/JSW-10-the-story",
  state: "collecting", action: "-", who: "-", code: "-", qa: "reported", round: 0, rounds: 3, waiting: [], findings: [],
  worktree_due: false, reason: "", read_at: "2026-12-01T10:00:00Z", plan_error: "", plan_exit: 0,
  features: [feature("JSW-11", "merged", "The model"), feature("JSW-12", "ready", "The page", ["JSW-11"]),
    feature("JSW-13", "blocked", "דוקומנטציה", ["JSW-12"])],
  edges: [{ from: "JSW-11", to: "JSW-12" }, { from: "JSW-12", to: "JSW-13" }],
  instance: null, landing: null, land_refusal: "the story has no worktree yet", qa_plans: [], qa_result: "", hold: null, qa_untested: [], qa_runs: [], notices: [], start_policy: "button",
  reading: null, cutting: null, actions: [],
  request: { id: 4, title: "Stories in the app", status: "planned", project: "jsw", text: "Why: **order** matters." },
  ...over,
});

describe("StoryMain", () => {
  it("says which of the story and its features are ready for Done, and only then (JSW-92)", async () => {
    signIn(false);
    vi.mocked(api.getStory).mockResolvedValue(story({ notices: ["JSW-10", "JSW-11"] }));
    renderApp("/stories/JSW-10");
    const notice = await screen.findByTestId("story-ready-for-done");
    expect(notice).toHaveTextContent("Ready for Done");
    expect(notice).toHaveTextContent("JSW-10, JSW-11 merged: move them to Done in Jira");
  });

  it("shows no ready-for-Done notice when the machine gives none", async () => {
    signIn(false);
    vi.mocked(api.getStory).mockResolvedValue(story());
    renderApp("/stories/JSW-10");
    await screen.findByRole("heading", { level: 1, name: "Story JSW-10" });
    expect(screen.queryByTestId("story-ready-for-done")).not.toBeInTheDocument();
  });

  it("shows the story's plan as a graph, each feature's state, its order and the request beside it", async () => {
    signIn(false);
    vi.mocked(api.getStory).mockResolvedValue(story());
    renderApp("/stories/JSW-10");
    expect(await screen.findByRole("heading", { level: 1, name: "Story JSW-10" })).toBeInTheDocument();
    expect(screen.getByTestId("story-state")).toHaveTextContent("Collecting features");
    expect(screen.getByTestId("story-branch")).toHaveTextContent("feature/JSW-10-the-story");
    const list = screen.getByRole("list", { name: "Features" });
    const items = within(list).getAllByRole("listitem");
    expect(items.map((i) => within(i).getByRole("link").textContent)).toEqual(["JSW-11", "JSW-12", "JSW-13"]);
    expect(items[2]).toHaveTextContent("blocked");
    expect(items[2]).toHaveTextContent("waits for JSW-12");
    expect(items[2]).toHaveTextContent("depends on JSW-12");
    expect(screen.getByTestId("story-dag-edge-JSW-11-JSW-12")).toHaveAttribute("data-met", "true");
    expect(screen.getByTestId("story-dag-edge-JSW-12-JSW-13")).toHaveAttribute("data-met", "false");
    expect(screen.getByTestId("story-edge-JSW-12-JSW-11")).toHaveTextContent("JSW-12 depends on JSW-11");
    // Signed out: no Start, no edge edits, no landing.
    expect(screen.queryByRole("button", { name: "Start" })).toBeNull();
    expect(screen.queryByTestId("story-edge-add")).toBeNull();
    expect(screen.queryByTestId("story-land-button")).toBeNull();
    expect(screen.getByTestId("story-land-refusal")).toHaveTextContent("the story has no worktree yet");
    expect(screen.getByTestId("story-request")).toHaveTextContent("Stories in the app");
    await expectNoAxeViolations(document.body);
  });

  it("starts a ready feature, edits the order and reads the plan again (staff)", async () => {
    signIn(true);
    vi.mocked(api.getStory).mockResolvedValue(story());
    vi.mocked(api.startFeature).mockResolvedValue({} as never);
    vi.mocked(api.readStory).mockResolvedValue({} as never);
    vi.mocked(api.editStoryEdge).mockResolvedValue({} as never);
    const user = userEvent.setup();
    renderApp("/stories/JSW-10");
    await user.click(await screen.findByRole("button", { name: "Start" }));
    expect(api.startFeature).toHaveBeenCalledWith("JSW-10", "JSW-12");
    await user.click(screen.getByRole("button", { name: "Remove: JSW-13 depends on JSW-12" }));
    expect(api.editStoryEdge).toHaveBeenCalledWith("JSW-10", "JSW-13", "JSW-12", "remove");
    await user.click(screen.getByRole("button", { name: "Read again" }));
    expect(api.readStory).toHaveBeenCalledWith("JSW-10");
    await waitFor(() => expect(vi.mocked(api.getStory).mock.calls.length).toBeGreaterThan(1));
  });

  it("offers Start for a feature merge already cut with no executor run yet, never for one past its start", async () => {
    signIn(true);
    const cut: StoryFeature = { ...feature("JSW-12", "in-progress", "The page"), action: "execute", who: "model", startable: true };
    const going: StoryFeature = { ...feature("JSW-13", "in-progress", "The docs"), action: "execute", who: "model" };
    vi.mocked(api.getStory).mockResolvedValue(story({ features: [feature("JSW-11", "merged", "The model"), cut, going], edges: [] }));
    vi.mocked(api.startFeature).mockResolvedValue({} as never);
    const user = userEvent.setup();
    renderApp("/stories/JSW-10");
    await user.click(await screen.findByTestId("story-feature-JSW-12-start"));
    expect(api.startFeature).toHaveBeenCalledWith("JSW-10", "JSW-12");
    expect(screen.queryByTestId("story-feature-JSW-13-start")).toBeNull();
  });

  it("says why an edge was refused", async () => {
    signIn(true);
    vi.mocked(api.getStory).mockResolvedValue(story());
    vi.mocked(api.editStoryEdge).mockRejectedValue(new ApiError(409, "JSW-11 can't depend on JSW-13: that closes a cycle", { error: "JSW-11 can't depend on JSW-13: that closes a cycle" }));
    const user = userEvent.setup();
    renderApp("/stories/JSW-10");
    await user.click(await screen.findByRole("button", { name: "Remove: JSW-12 depends on JSW-11" }));
    expect(await screen.findByTestId("story-refused")).toHaveTextContent("closes a cycle");
  });

  it("keeps the picked edge when adding it was refused, and clears it once added", async () => {
    signIn(true);
    vi.mocked(api.getStory).mockResolvedValue(story());
    vi.mocked(api.editStoryEdge).mockRejectedValueOnce(new ApiError(409, "that closes a cycle", { error: "JSW-11 can't depend on JSW-13: that closes a cycle" }));
    const user = userEvent.setup();
    renderApp("/stories/JSW-10");
    const pick = async (name: string, key: string) => {
      await user.click(await screen.findByRole("combobox", { name }));
      await user.click(within(screen.getByRole("listbox")).getByRole("option", { name: new RegExp(`^${key} `) }));
    };
    await pick("Feature", "JSW-11");
    await pick("Depends on", "JSW-13");
    await user.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByTestId("story-refused")).toHaveTextContent("closes a cycle");
    expect(api.editStoryEdge).toHaveBeenCalledWith("JSW-10", "JSW-11", "JSW-13", "add");
    expect(screen.getByRole("combobox", { name: "Feature" })).toHaveTextContent("JSW-11");
    expect(screen.getByRole("combobox", { name: "Depends on" })).toHaveTextContent("JSW-13");
    // Added: both cleared for the next edge.
    vi.mocked(api.editStoryEdge).mockResolvedValueOnce({} as never);
    await user.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Feature" })).not.toHaveTextContent("JSW-11"));
    expect(screen.getByRole("combobox", { name: "Depends on" })).not.toHaveTextContent("JSW-13");
  });

  it("sets who starts a ready feature as the story's grant", async () => {
    signIn(true);
    vi.mocked(api.getStory).mockResolvedValue(story());
    vi.mocked(grantsApi.setGrant).mockResolvedValue({} as never);
    const user = userEvent.setup();
    renderApp("/stories/JSW-10");
    await user.click(await screen.findByRole("radio", { name: "Automatically" }));
    expect(grantsApi.setGrant).toHaveBeenCalledWith("jsw", { scope: "start-features", level: "issue", issue_key: "JSW-10", allow: true });
  });

  it("lands the story into development once its landing can queue", async () => {
    signIn(true);
    const ready = story({
      state: "approved", action: "merge", who: "user", worktree_due: true, reason: "o/app#9 open", land_refusal: "",
      features: [feature("JSW-11", "merged", "The model")], edges: [],
      instance: { id: 7, worktree_path: "/w/worktree-JSW-10", branch: "feature/JSW-10-the-story", state: "running", n: 3 },
      qa_plans: [{ feature: "JSW-11", plan: "docs/qa/JSW-11.md", result: "" }],
    });
    vi.mocked(api.getStory).mockResolvedValue(ready);
    vi.mocked(api.landStory).mockResolvedValue({} as never);
    const user = userEvent.setup();
    renderApp("/stories/JSW-10");
    expect(await screen.findByTestId("story-worktree")).toHaveTextContent("/w/worktree-JSW-10");
    expect(screen.getByTestId("story-qa-plans")).toHaveTextContent("JSW-11");
    await user.click(screen.getByRole("button", { name: "Land into development" }));
    expect(api.landStory).toHaveBeenCalledWith("JSW-10");
    expect(screen.queryByTestId("story-qa-untested")).toBeNull();
  });

  it("names each feature its QA doesn't test, and why (JSW-115)", async () => {
    signIn(true);
    vi.mocked(api.getStory).mockResolvedValue(story({
      state: "qa", action: "qa", who: "model", worktree_due: true, features: [feature("JSW-11", "merged", "The model"), feature("JSW-12", "merged", "The view")], edges: [],
      instance: { id: 7, worktree_path: "/w/worktree-JSW-10", branch: "feature/JSW-10-the-story", state: "running", n: 3 },
      qa_plans: [{ feature: "JSW-11", plan: "docs/qa/JSW-11.md", result: "" }],
      qa_untested: [{ feature: "JSW-12", why: "QA owed: out of time", owed: true }],
    }));
    renderApp("/stories/JSW-10");
    const rows = await screen.findAllByTestId("story-qa-untested");
    expect(rows).toHaveLength(1);
    expect(rows[0]).toHaveTextContent("Not tested by the story's QA: JSW-12 (QA owed: out of time)");
  });

  it("dismisses a finding with a reason, the user's command run by the plugin (JSW-92)", async () => {
    signIn(true);
    vi.mocked(api.getStory).mockResolvedValue(story({ state: "failed", qa: "required", round: 1, qa_result: "failed",
      findings: [{ id: "10231", first: "Finding: the total is wrong" }] }));
    vi.mocked(api.storyCommand).mockResolvedValue({} as never);
    const user = userEvent.setup();
    renderApp("/stories/JSW-10");
    const findings = await screen.findByTestId("story-findings");
    expect(findings).toHaveTextContent("Open findings: 1");
    expect(findings).toHaveTextContent("the total is wrong");
    await user.click(within(findings).getByRole("button", { name: "Dismiss" }));
    const confirm = screen.getByRole("button", { name: "Dismiss the finding" });
    expect(confirm).toBeDisabled();  // a reason first
    await user.type(screen.getByRole("textbox", { name: "Why (written on the story)" }), "not this story's");
    await user.click(confirm);
    expect(api.storyCommand).toHaveBeenCalledWith("JSW-10", "dismiss", { finding: "10231", reason: "not this story's" });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Dismiss the finding" })).not.toBeInTheDocument());
  });

  it("confirms the fixes and lands without passing QA with a reason; shows every QA run and the fixes feature", async () => {
    signIn(true);
    const fixes = { ...feature("JSW-14", "in-progress", "Fixes, round 1"), kind: "fixes" as const };
    vi.mocked(api.getStory).mockResolvedValue(story({
      state: "failed", action: "confirm-fixes", who: "user", qa: "required", round: 1, qa_result: "failed",
      features: [...story().features, fixes],
      qa_runs: [{ id: 41, status: "done", outcome: "failed", marker: "QA FAILED 1/3: the total is wrong", plan: "JSW-11", created: "2026-12-01T10:00:00Z", finished: null },
        { id: 40, status: "done", outcome: "passed", marker: "", plan: "findings", created: "2026-11-30T10:00:00Z", finished: null }],
    }));
    vi.mocked(api.storyCommand).mockResolvedValue({} as never);
    const user = userEvent.setup();
    renderApp("/stories/JSW-10");
    expect(await screen.findByTestId("story-qa-setting")).toHaveTextContent("QA required · round 1 of 3");
    expect(screen.getByTestId("story-qa-run-41")).toHaveTextContent("JSW-11's plan · failed");
    expect(screen.getByTestId("story-qa-run-41")).toHaveTextContent("QA FAILED 1/3: the total is wrong");
    expect(screen.getByTestId("story-qa-run-40")).toHaveTextContent("the open findings · passed");
    expect(within(screen.getByTestId("story-qa-run-41")).getByRole("link", { name: "run 41" })).toHaveAttribute("href", "/issues/JSW-10/qa");
    expect(screen.getByTestId("story-fixes-JSW-14")).toHaveTextContent("Fixes feature JSW-14 · in progress");
    await user.click(screen.getByRole("button", { name: "Confirm fixes" }));
    expect(api.storyCommand).toHaveBeenCalledWith("JSW-10", "confirm-fixes", {});
    await user.click(screen.getByRole("button", { name: "Land without passing QA" }));
    await user.type(screen.getByRole("textbox", { name: "Why it lands without passing QA (written on the story)" }), "staging is down");
    await user.click(screen.getByRole("button", { name: "Record the override" }));
    expect(api.storyCommand).toHaveBeenCalledWith("JSW-10", "override", { reason: "staging is down" });
    await expectNoAxeViolations(screen.getByTestId("story-qa"));
  });

  it("offers no QA command to a reader, and none once QA passed", async () => {
    signIn(false);
    vi.mocked(api.getStory).mockResolvedValue(story({ qa: "required", qa_result: "failed", action: "confirm-fixes",
      findings: [{ id: "1", first: "Finding: x" }] }));
    renderApp("/stories/JSW-10");
    await screen.findByTestId("story-findings");
    expect(screen.queryByRole("button", { name: "Dismiss" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Confirm fixes" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Land without passing QA" })).not.toBeInTheDocument();
    expect(screen.getByTestId("story-qa-runs-none")).toHaveTextContent("No QA run of the story yet.");
  });

  it("shows the landing hold as the machine read it, and releases it with a reason (JSW-92)", async () => {
    signIn(true);
    vi.mocked(api.getStory).mockResolvedValue(story({ state: "qa", action: "qa", who: "model", qa: "required",
      hold: { state: "held", since: "2026-12-08T20:00:00Z" } }));
    vi.mocked(api.storyCommand).mockResolvedValue({} as never);
    const user = userEvent.setup();
    renderApp("/stories/JSW-10");
    const hold = await screen.findByTestId("story-hold");
    expect(hold).toHaveAttribute("data-state", "held");
    expect(hold).toHaveTextContent("The landing lock is held for this story's QA since");
    await user.click(within(hold).getByRole("button", { name: "Release the hold" }));
    const confirm = within(hold).getByRole("button", { name: "Release" });
    expect(confirm).toBeDisabled();  // a reason first
    await user.type(within(hold).getByRole("textbox", { name: "Why it is released (written on the story)" }), "abandoned");
    await user.click(confirm);
    expect(api.storyCommand).toHaveBeenCalledWith("JSW-10", "release-hold", { reason: "abandoned" });
    await waitFor(() => expect(within(hold).queryByRole("button", { name: "Release" })).not.toBeInTheDocument());
    await expectNoAxeViolations(hold);
  });

  it("says an expired hold, offers no Release to a reader, and shows nothing without a hold", async () => {
    signIn(false);
    vi.mocked(api.getStory).mockResolvedValue(story({ hold: { state: "expired", since: "" } }));
    renderApp("/stories/JSW-10");
    const hold = await screen.findByTestId("story-hold");
    expect(hold).toHaveTextContent("past its time limit (JST_QA_HOLD_TTL)");
    expect(within(hold).queryByRole("button")).not.toBeInTheDocument();
  });

  it("shows no hold when the lock holds for none", async () => {
    signIn(true);
    vi.mocked(api.getStory).mockResolvedValue(story());
    renderApp("/stories/JSW-10");
    await screen.findByTestId("story-land");
    expect(screen.queryByTestId("story-hold")).not.toBeInTheDocument();
  });

  it("says when the key isn't a story", async () => {
    signIn(false);
    vi.mocked(api.getStory).mockRejectedValue(new ApiError(404, "no", { error: "no" }));
    renderApp("/stories/JSW-9");
    expect(await screen.findByTestId("story-error")).toHaveTextContent("JSW-9 isn't a story here");
  });
});
