import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import type { WaitingQuestion } from "../../api/ideas";
import { expectNoAxeViolations } from "../../test/axe";
import { appEvent, installEventSource, openEventStream } from "../../test/eventSource";
import { renderApp } from "../../test/renderApp";
import { MAIN_ENVIRONMENT } from "../../test/runs";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/ideas", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/ideas")>()),
  answerIdeaQuestion: vi.fn(),
  listWaitingQuestions: vi.fn(),
}));
vi.mock("../../api/jobs", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/jobs")>()),
  listJobsIn: vi.fn(),
}));
vi.mock("../../api/loginRequests", () => ({ listLoginRequests: vi.fn() }));
vi.mock("../../api/machineJobs", () => ({ listWaitingMachineJobs: vi.fn() }));
import * as authApi from "../../api/auth";
import * as jobsApi from "../../api/jobs";
import * as ideasApi from "../../api/ideas";
import * as loginRequestsApi from "../../api/loginRequests";
import * as machineJobsApi from "../../api/machineJobs";
import { NAV_COUNT_POLL_MS } from "../shared/pollPeriods";
import { SIDEBAR_STORAGE_KEY } from "../main/sidebarState";

const waiting = (id: number, over: Partial<WaitingQuestion> = {}): WaitingQuestion => ({
  id, number: 1, text: `Question ${id}?`, suggestion: "", status: "open", answer: "", answered_by: "", answered_at: null, relayed: false,
  withdraw_reason: "", created: "2026-11-28T10:00:00Z",
  idea: { id: 1, title: "Teams of agents", status: "exploring" }, project: { slug: "cta", name: "Chess trainer" }, ...over,
});
const QUESTIONS = [
  waiting(11, { number: 1, text: "Who holds the lead seat?", suggestion: "The *oldest* session." }),
  waiting(12, { number: 2, text: "How many members?" }),
  waiting(21, { number: 1, text: "Which provider first?", idea: { id: 4, title: "שאלות פתוחות", status: "seed" }, project: { slug: "jsw", name: "jira-sdlc" } }),
];

const PLAN = {
  id: 4, epic: null, project: "jsw", project_name: "jira-sdlc", title: "Review 02", skill: "architecture-review", args: "", drive: "fresh" as const,
  state: "plan_ready" as const, team: null, by: "admin", driver: null, session_id: "", created: "2026-11-30T10:00:00Z",
  updated: "2026-11-30T10:00:00Z", finished: null, nodes: 3, runs: 1, live_runs: 0, cost_usd: 1.2, seconds: 300,
  stop_reason: "", paused: null, report: null, type: "skill" as const, kind: null, manager_seat: "manager",
  agent_role: "reviewer" as const, agents: { total: 3, live: 0, done: 0 }, environment: MAIN_ENVIRONMENT,
};

const CARD_JOB: machineJobsApi.MachineJob = {
  id: 7, project: "jsw", project_name: "jira-sdlc", machine: "web-research", topic: "Tea", status: "running", at: "planReady", error: "",
  by: "admin", created: "2026-12-24T10:00:00Z", finished: null, steps_taken: 2,
  card: { id: 31, at: "planReady", title: "Research these questions?", answers: ["approve", "change"], takes_data: true },
};
const REQUEST: loginRequestsApi.LoginRequest = {
  id: "abc1", state: "pending", check: "KXT-479", label: "deploys", scopes: ["read"], lane: [], hours: 12, created: "2026-12-24T10:00:00Z",
  expires_at: "2026-12-24T10:10:00Z", ends_in_s: 600, conversation_id: "conv-7", conversation: null, address: "127.0.0.1", replaces: null,
  allowed_scopes: [], allowed_hours: null, answered_by: "", answered_at: null, session: null,
};

const setUp = (staff: boolean) => {
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: staff, username: staff ? "admin" : "", is_staff: staff, instance: null, station: "pc1", main_url: "" });
  vi.mocked(ideasApi.listWaitingQuestions).mockResolvedValue({ questions: QUESTIONS, count: 3 });
  vi.mocked(jobsApi.listJobsIn).mockResolvedValue({ jobs: [] });
  vi.mocked(machineJobsApi.listWaitingMachineJobs).mockResolvedValue({ jobs: [] });
  vi.mocked(loginRequestsApi.listLoginRequests).mockResolvedValue({ requests: [] });
};

beforeEach(() => vi.clearAllMocks());

describe("Waiting on you", () => {
  it("lists the jobs whose plan card waits for the user, each linking to its page (JSW-62)", async () => {
    setUp(true);
    vi.mocked(jobsApi.listJobsIn).mockResolvedValue({ jobs: [PLAN] });
    renderApp("/waiting");
    const plans = await screen.findByTestId("waiting-plans");
    expect(within(plans).getByRole("link", { name: "Open the plan of Review 02" })).toHaveAttribute("href", "/projects/jsw/jobs/4");
    expect(jobsApi.listJobsIn).toHaveBeenCalledWith(["plan_ready"]);
  });

  it("with only a plan waiting, doesn't say nothing waits, and the sidebar counts the plan", async () => {
    setUp(true);
    vi.mocked(ideasApi.listWaitingQuestions).mockResolvedValue({ questions: [], count: 0 });
    vi.mocked(jobsApi.listJobsIn).mockResolvedValue({ jobs: [PLAN] });
    renderApp("/waiting");
    await screen.findByTestId("waiting-plans");
    await waitFor(() => expect(screen.getByTestId("layout-nav-count-waiting")).toHaveTextContent("1"));
    expect(within(screen.getByRole("navigation", { name: "Main navigation" })).getByRole("link", { name: "Waiting on you: 1 to answer" })).toBeInTheDocument();
    expect(screen.queryByTestId("waiting-empty")).not.toBeInTheDocument();
  });

  it("lists the version 2 jobs whose card waits, with the command that shows it, and counts them", async () => {
    setUp(true);
    vi.mocked(ideasApi.listWaitingQuestions).mockResolvedValue({ questions: [], count: 0 });
    vi.mocked(machineJobsApi.listWaitingMachineJobs).mockResolvedValue({ jobs: [CARD_JOB] });
    const { container } = renderApp("/waiting");
    const card = await screen.findByTestId("waiting-card-7");
    for (const text of ["Tea", "Research these questions?", "jira-sdlc", "jsw machine show 7"]) expect(within(card).getByText(text)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("layout-nav-count-waiting")).toHaveTextContent("1"));
    expect(screen.queryByTestId("waiting-empty")).not.toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("shows a job with a card and a session asking to sign in together, and counts both (backlog item 49)", async () => {
    setUp(true);
    vi.mocked(ideasApi.listWaitingQuestions).mockResolvedValue({ questions: [], count: 0 });
    vi.mocked(machineJobsApi.listWaitingMachineJobs).mockResolvedValue({ jobs: [CARD_JOB] });
    vi.mocked(loginRequestsApi.listLoginRequests).mockResolvedValue({ requests: [REQUEST] });
    const { container } = renderApp("/waiting");
    expect(await screen.findByTestId("waiting-card-7")).toBeInTheDocument();
    const asking = await screen.findByTestId("waiting-sign-ins");
    expect(within(asking).getByRole("link")).toHaveAttribute("href", "/allow/abc1");
    expect(within(asking).getByText("KXT-479")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("layout-nav-count-waiting")).toHaveTextContent("2"));
    expect(screen.queryByTestId("waiting-empty")).not.toBeInTheDocument();
    await expectNoAxeViolations(container);
  });

  it("with only a session asking to sign in, doesn't say nothing waits", async () => {
    setUp(true);
    vi.mocked(ideasApi.listWaitingQuestions).mockResolvedValue({ questions: [], count: 0 });
    vi.mocked(loginRequestsApi.listLoginRequests).mockResolvedValue({ requests: [REQUEST] });
    renderApp("/waiting");
    await screen.findByTestId("waiting-sign-ins");
    await waitFor(() => expect(screen.getByTestId("layout-nav-count-waiting")).toHaveTextContent("1"));
    expect(screen.queryByTestId("waiting-empty")).not.toBeInTheDocument();
  });

  it("lists every project's open questions by idea, each idea linking to its panel, and counts them in the sidebar", async () => {
    setUp(false);
    renderApp("/waiting");
    expect(await screen.findByRole("heading", { level: 1, name: "Waiting on you" })).toBeInTheDocument();
    const list = await screen.findByTestId("waiting-list");
    const teams = within(list).getByTestId("waiting-idea-1");
    expect(within(teams).getByText("Chess trainer")).toBeInTheDocument();
    expect(within(teams).getByTestId("waiting-idea-1-link")).toHaveAttribute("href", "/projects/cta/ideas?idea=1");
    expect(within(teams).getAllByRole("region")).toHaveLength(2);
    expect(within(list).getByTestId("waiting-idea-4-link")).toHaveAttribute("href", "/projects/jsw/ideas?idea=4");
    expect(within(teams).getByTestId("waiting-question-11-suggestion")).toHaveTextContent("The oldest session.");
    // Signed out: the answer boxes are off, with the hint.
    for (const box of within(teams).getAllByRole("textbox", { name: "Your answer" })) expect(box).toBeDisabled();
    expect(screen.getByTestId("waiting-sign-in-hint")).toBeInTheDocument();
    // The sidebar: the page's entry, current, with its count.
    const nav = screen.getByRole("navigation", { name: "Main navigation" });
    const entry = within(nav).getByRole("link", { name: "Waiting on you: 3 to answer" });
    expect(entry).toHaveAttribute("aria-current", "page");
    expect(within(entry).getByTestId("layout-nav-count-waiting")).toHaveTextContent("3");
    expect(document.title).toContain("Waiting on you");
    await expectNoAxeViolations(document.documentElement);
  });

  it("answers a question inline, and the list reads again", async () => {
    setUp(true);
    vi.mocked(ideasApi.answerIdeaQuestion).mockResolvedValue({ ...QUESTIONS[1], status: "answered", answer: "Two." });
    renderApp("/waiting");
    const card = await screen.findByTestId("waiting-question-12");
    await userEvent.type(within(card).getByRole("textbox", { name: "Your answer" }), "Two.");
    vi.mocked(ideasApi.listWaitingQuestions).mockResolvedValue({ questions: QUESTIONS.filter((q) => q.id !== 12), count: 2 });
    await userEvent.click(within(card).getByRole("button", { name: "Answer" }));
    await waitFor(() => expect(ideasApi.answerIdeaQuestion).toHaveBeenCalledWith("cta", 1, 2, "Two."));
    await waitFor(() => expect(screen.queryByTestId("waiting-question-12")).not.toBeInTheDocument());
  });

  it("shows an answer's refusal on its question", async () => {
    setUp(true);
    vi.mocked(ideasApi.answerIdeaQuestion).mockRejectedValue(new ApiError(409, "409", { error: "question 2 is not open" }));
    renderApp("/waiting");
    const card = await screen.findByTestId("waiting-question-12");
    await userEvent.type(within(card).getByRole("textbox", { name: "Your answer" }), "Two.");
    await userEvent.click(within(card).getByRole("button", { name: "Answer" }));
    expect(await within(card).findByTestId("waiting-question-12-refused")).toHaveTextContent("question 2 is not open");
  });

  it("says when nothing is waiting, and the sidebar shows no count", async () => {
    setUp(false);
    vi.mocked(ideasApi.listWaitingQuestions).mockResolvedValue({ questions: [], count: 0 });
    renderApp("/waiting");
    expect(await screen.findByTestId("waiting-empty")).toHaveTextContent("Nothing is waiting on you.");
    expect(within(screen.getByRole("navigation", { name: "Main navigation" })).getByRole("link", { name: "Waiting on you" })).toBeInTheDocument();
    expect(screen.queryByTestId("layout-nav-count-waiting")).not.toBeInTheDocument();
  });

  it("reads the page and the count again on any project's idea event, and doesn't poll while the stream is up (JSW-42)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      installEventSource();
      setUp(false);
      renderApp("/waiting");
      await screen.findByTestId("waiting-list");
      const stream = openEventStream();
      await waitFor(() => expect(screen.getByTestId("layout-nav-count-waiting")).toHaveTextContent("3"));
      vi.mocked(ideasApi.listWaitingQuestions).mockClear();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(NAV_COUNT_POLL_MS * 2);
      });
      expect(ideasApi.listWaitingQuestions).not.toHaveBeenCalled();
      vi.mocked(ideasApi.listWaitingQuestions).mockResolvedValue({ questions: QUESTIONS.slice(0, 1), count: 1 });
      stream.send(appEvent({ type: "idea.question_answered", project_slug: "jsw", subject_type: "Idea", subject_id: 4, payload: { question: 1, relayed: true } }));
      // The page and the sidebar's count each read once.
      await waitFor(() => expect(ideasApi.listWaitingQuestions).toHaveBeenCalledTimes(2));
      await waitFor(() => expect(screen.getByTestId("layout-nav-count-waiting")).toHaveTextContent("1"));
      expect(screen.queryByTestId("waiting-idea-4")).not.toBeInTheDocument();
      // Not an idea's: nothing.
      stream.send(appEvent({ type: "backlog_item.added", project_slug: "cta" }));
      await act(async () => undefined);
      expect(ideasApi.listWaitingQuestions).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows the count on the collapsed sidebar's folder and in its menu", async () => {
    setUp(false);
    localStorage.setItem(SIDEBAR_STORAGE_KEY, "collapsed");
    renderApp("/projects");
    const nav = await screen.findByRole("navigation", { name: "Main navigation" });
    const folder = await within(nav).findByRole("button", { name: "Workspace (3 waiting)" });
    await userEvent.click(folder);
    expect(await screen.findByRole("menuitem", { name: "Waiting on you: 3 to answer" })).toBeInTheDocument();
  });
});
