import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";
import { ApiError } from "../../api/client";
import type { Epic, EpicRow } from "../../api/epics";
import type { Project } from "../../api/types";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/epics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/epics")>()),
  getEpic: vi.fn(), getEpicJira: vi.fn(), listEpics: vi.fn(), createEpic: vi.fn(), linkToEpic: vi.fn(), unlinkFromEpic: vi.fn(),
}));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()),
  getProject: vi.fn(),
  listProjects: vi.fn(),
}));

import * as authApi from "../../api/auth";
import * as api from "../../api/epics";
import * as workspace from "../../api/workspace";

const signIn = (staff: boolean) =>
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "s" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });

const z = { done: 0, left: 0, unknown: 0 };
const linked = { by: "s", linked: "2026-12-01T10:00:00Z" };

const epic = (over: Partial<Epic> = {}): Epic => ({
  key: "JSW-70", project: "jsw", summary: "Asks and decisions", status: "In Progress", status_category: "indeterminate", progress: "left",
  issues: [
    { key: "JSW-71", summary: "The ask card", type: "Task", status: "Done", status_category: "done", progress: "done", story: false },
    { key: "JSW-72", summary: "The decisions view", type: "Story", status: "In Progress", status_category: "indeterminate", progress: "left", story: true,
      story_state: "collecting", features: [{ key: "JSW-73", summary: "Its page", status: "To Do", progress: "left", state: "ready" }] },
  ],
  ideas: [{ ...linked, link: 1, id: 19, title: "החלטות", status: "exploring", progress: "left", open_questions: [{ number: 2, text: "Who decides?" }], answered_questions: 1 }],
  items: [{ ...linked, link: 2, id: 146, title: "Epics", status: "planned", progress: "left", issues: [{ key: "JSW-74", summary: "", status: "", known: true }] }],
  requests: [{ ...linked, link: 3, id: 35, title: "Epics request", status: "planned", progress: "left", issues: [] }],
  jobs: [{ ...linked, link: 4, id: 5, title: "Review 02", state: "done", progress: "done" }, { ...linked, link: 6, id: 9, progress: "unknown", gone: true }],
  refs: [{ ...linked, link: 5, ref: "backlog/investigations/decisions-view/01-design.md" }],
  counts: { issues: { ...z, done: 1, left: 1 }, ideas: { ...z, left: 1 }, decisions: { ...z, done: 1, left: 1 }, items: { ...z, left: 1 },
    requests: { ...z, left: 1 }, jobs: { ...z, done: 1, unknown: 1 } },
  total: { done: 3, left: 5, unknown: 1 },
  read_only: "",
  ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.getEpicJira).mockResolvedValue({ key: "JSW-70", url: "https://x.atlassian.net/browse/JSW-70", summary: "Asks and decisions",
    status: "In Progress", description: "Everything about **asks**." });
});

describe("EpicMain", () => {
  it("shows the epic, each kind with its rows, their pages and progress, and done and left", async () => {
    signIn(false);
    vi.mocked(api.getEpic).mockResolvedValue(epic());
    renderApp("/epics/JSW-70");
    expect(await screen.findByRole("heading", { level: 1, name: "Epic JSW-70" })).toBeInTheDocument();
    expect(screen.getByTestId("epic-summary")).toHaveTextContent("Asks and decisions");
    expect(screen.getByTestId("epic-total")).toHaveTextContent("3 done, 5 left, 1 not read yet");
    expect(await screen.findByTestId("epic-description")).toHaveTextContent("Everything about asks.");
    expect(screen.getByTestId("epic-jira-link")).toHaveAttribute("href", "https://x.atlassian.net/browse/JSW-70");
    // Issues: a task to its issue page, a story to its story page with its features.
    expect(screen.getByTestId("epic-issue-JSW-71-link")).toHaveAttribute("href", "/issues/JSW-71");
    expect(screen.getByTestId("epic-issue-JSW-72-link")).toHaveAttribute("href", "/stories/JSW-72");
    expect(screen.getByTestId("epic-issue-JSW-72-features")).toHaveTextContent("JSW-73");
    expect(screen.getByTestId("epic-issues-row-JSW-71-progress")).toHaveTextContent("Done");
    expect(screen.getByTestId("epic-issues-counts")).toHaveTextContent("1 done, 1 left");
    // Ideas with their open questions, decisions counted; items, requests and jobs link to their own pages.
    expect(screen.getByTestId("epic-idea-19-link")).toHaveAttribute("href", "/projects/jsw/ideas?idea=19");
    expect(screen.getByTestId("epic-idea-19-questions")).toHaveTextContent("Who decides?");
    expect(screen.getByTestId("epic-decisions")).toHaveTextContent("Decisions: 1 done, 1 left");
    expect(screen.getByTestId("epic-item-146-link")).toHaveAttribute("href", "/projects/jsw/backlog?item=146");
    expect(screen.getByTestId("epic-request-35-link")).toHaveAttribute("href", "/projects/jsw/backlog?request=35");
    expect(screen.getByTestId("epic-job-5-link")).toHaveAttribute("href", "/projects/jsw/jobs/5");
    expect(screen.getByTestId("epic-jobs-row-6")).toHaveTextContent("#9 (gone)");
    expect(screen.getByTestId("epic-refs")).toHaveTextContent("backlog/investigations/decisions-view/01-design.md");
    // Signed out: no link form, no unlink.
    expect(screen.queryByTestId("epic-link-form")).toBeNull();
    expect(screen.queryByTestId("epic-ideas-row-1-unlink")).toBeNull();
    await expectNoAxeViolations(document.body);
  });

  it("links and unlinks here (staff), and says why a link is refused", async () => {
    signIn(true);
    vi.mocked(api.getEpic).mockResolvedValue(epic());
    vi.mocked(api.unlinkFromEpic).mockResolvedValue(epic({ ideas: [] }));
    vi.mocked(api.linkToEpic).mockRejectedValueOnce(new ApiError(409, "Conflict", { error: "job 5 is on JSW-70 already" }));
    vi.mocked(api.linkToEpic).mockResolvedValueOnce(epic());
    const user = userEvent.setup();
    renderApp("/epics/JSW-70");
    await user.click(await screen.findByTestId("epic-ideas-row-1-unlink"));
    expect(api.unlinkFromEpic).toHaveBeenCalledWith("JSW-70", "idea", 19);
    await waitFor(() => expect(screen.queryByTestId("epic-idea-19-link")).toBeNull());
    const add = screen.getByTestId("epic-link-add");
    expect(add).toBeDisabled();
    await user.type(screen.getByTestId("epic-link-target"), "5");
    await user.click(add);
    expect(api.linkToEpic).toHaveBeenCalledWith("JSW-70", "idea", "5");
    expect(await screen.findByTestId("epic-refused")).toHaveTextContent("job 5 is on JSW-70 already");
    await user.click(add);
    await waitFor(() => expect(api.linkToEpic).toHaveBeenCalledTimes(2));
  });

  it("says when the key isn't an epic of the project", async () => {
    signIn(false);
    vi.mocked(api.getEpic).mockRejectedValueOnce(new ApiError(404, "Not Found", { error: "no" }));
    renderApp("/epics/JSW-1");
    expect(await screen.findByTestId("epic-error")).toHaveTextContent("JSW-1 isn't an Epic of this project");
  });

  it("keeps the page when Jira can't be read live", async () => {
    signIn(false);
    vi.mocked(api.getEpic).mockResolvedValue(epic());
    vi.mocked(api.getEpicJira).mockRejectedValue(new ApiError(502, "Bad Gateway", { error: "jira down" }));
    renderApp("/epics/JSW-70");
    expect(await screen.findByTestId("epic-jira-error")).toBeInTheDocument();
    expect(screen.getByTestId("epic-issue-JSW-71-link")).toBeInTheDocument();
  });
});

const PROJECT = { id: 1, slug: "jsw", name: "jira-sdlc", jira_key: "JSW", jira_url: "", repo_path: "/r", counts: {} } as unknown as Project;
const row = (key: string, summary: string, done: number, left: number): EpicRow => ({
  key, summary, status: "In Progress", status_category: "indeterminate", progress: "left", total: { done, left, unknown: 0 },
  counts: epic().counts, links: 4, issues: 2,
});

describe("EpicsTab", () => {
  it("lists every epic with done and left, and makes a new one in Jira (staff), then opens its page", async () => {
    signIn(true);
    vi.mocked(workspace.getProject).mockResolvedValue(PROJECT);
    vi.mocked(workspace.listProjects).mockResolvedValue([PROJECT]);
    vi.mocked(api.listEpics).mockResolvedValue({ epics: [row("JSW-70", "Asks and decisions", 3, 5), row("JSW-80", "Teams", 0, 2)], count: 2 });
    vi.mocked(api.createEpic).mockResolvedValue({ key: "JSW-81", read: true, epic: null });
    vi.mocked(api.getEpic).mockResolvedValue(epic({ key: "JSW-81", summary: "Jobs" }));
    const user = userEvent.setup();
    renderApp("/projects/jsw/epics");
    expect(await screen.findByTestId("epics-row-JSW-70-link")).toHaveAttribute("href", "/epics/JSW-70");
    expect(screen.getByTestId("epics-row-JSW-70-done")).toHaveTextContent("3");
    expect(screen.getByTestId("epics-row-JSW-70-left")).toHaveTextContent("5");
    await user.click(screen.getByTestId("epics-add"));
    const dialog = await screen.findByTestId("epics-add-dialog");
    await user.type(screen.getByTestId("epics-add-dialog-summary"), "Jobs");
    await user.click(within(dialog).getByRole("button", { name: "Make it in Jira" }));
    expect(api.createEpic).toHaveBeenCalledWith("jsw", "Jobs", "");
    expect(await screen.findByRole("heading", { level: 1, name: "Epic JSW-81" })).toBeInTheDocument();
  });

  it("shows the list to anyone, its New epic off when signed out", async () => {
    signIn(false);
    vi.mocked(workspace.getProject).mockResolvedValue(PROJECT);
    vi.mocked(workspace.listProjects).mockResolvedValue([PROJECT]);
    vi.mocked(api.listEpics).mockResolvedValue({ epics: [], count: 0 });
    renderApp("/projects/jsw/epics");
    expect(await screen.findByText(/No epics yet/)).toBeInTheDocument();
    expect(screen.getByTestId("epics-add")).toBeDisabled();
    await expectNoAxeViolations(document.body);
  });
});
