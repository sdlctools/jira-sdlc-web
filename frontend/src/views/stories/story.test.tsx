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
}));
vi.mock("../../api/grants", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/grants")>()),
  setGrant: vi.fn(),
}));

import * as authApi from "../../api/auth";
import * as grantsApi from "../../api/grants";
import * as api from "../../api/stories";

const signIn = (staff: boolean) =>
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, own: null });

const feature = (key: string, state: StoryFeature["state"], summary: string, depends_on: string[] = []): StoryFeature => ({
  key, summary, status: "In Progress", depends_on, state, reason: state === "blocked" ? `by ${depends_on.join(" ")}` : "",
  kind: "feature", action: state === "ready" ? "cut" : "-", who: state === "ready" ? "script" : "-", code: "-",
  by: state === "blocked" ? depends_on : [],
  instance: null, run: null, landing: null, starting: null,
});

const story = (over: Partial<Story> = {}): Story => ({
  key: "JSW-10", summary: "The story", status: "In Progress", project: "jsw", branch: "feature/JSW-10-the-story",
  state: "collecting", action: "-", who: "-", code: "-", qa: "reported", round: 0, rounds: 3, waiting: [], findings: [],
  worktree_due: false, reason: "", read_at: "2026-12-01T10:00:00Z", plan_error: "", plan_exit: 0,
  features: [feature("JSW-11", "merged", "The model"), feature("JSW-12", "ready", "The page", ["JSW-11"]),
    feature("JSW-13", "blocked", "דוקומנטציה", ["JSW-12"])],
  edges: [{ from: "JSW-11", to: "JSW-12" }, { from: "JSW-12", to: "JSW-13" }],
  instance: null, landing: null, land_refusal: "the story has no worktree yet", qa_plans: [], qa_result: "", qa_untested: [], notices: [], start_policy: "button",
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
    vi.mocked(api.editStoryEdge).mockResolvedValue({ story: story() });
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
    vi.mocked(api.editStoryEdge).mockResolvedValueOnce({ story: story() });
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

  it("says when the key isn't a story", async () => {
    signIn(false);
    vi.mocked(api.getStory).mockRejectedValue(new ApiError(404, "no", { error: "no" }));
    renderApp("/stories/JSW-9");
    expect(await screen.findByTestId("story-error")).toHaveTextContent("JSW-9 isn't a story here");
  });
});
