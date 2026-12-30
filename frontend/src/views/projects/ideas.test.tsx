import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import i18n from "../../i18n";
import { ApiError } from "../../api/client";
import type { Idea, IdeaDetail, IdeaQuestion } from "../../api/ideas";
import type { Project } from "../../api/types";
import { expectNoAxeViolations } from "../../test/axe";
import { appEvent, installEventSource, openEventStream } from "../../test/eventSource";
import { pasteInto } from "../../test/pasteInto";
import { renderApp } from "../../test/renderApp";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/ideas", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/ideas")>()),
  listIdeas: vi.fn(),
  getIdea: vi.fn(),
  addIdea: vi.fn(),
  editIdea: vi.fn(),
  setIdeaStatus: vi.fn(),
  promoteIdea: vi.fn(),
  addIdeaQuestion: vi.fn(),
  answerIdeaQuestion: vi.fn(),
  withdrawIdeaQuestion: vi.fn(),
  listWaitingQuestions: vi.fn(),
}));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()),
  getProject: vi.fn(),
  listProjects: vi.fn(),
}));
import * as authApi from "../../api/auth";
import * as ideasApi from "../../api/ideas";
import * as workspace from "../../api/workspace";

const PROJECT = { id: 1, slug: "cta", name: "Chess trainer", jira_key: "CTA", jira_url: "", repo_path: "/r", counts: {} } as unknown as Project;
const idea = (id: number, over: Partial<Idea> = {}): Idea => ({
  id, epic: null, project: "cta", title: `Idea ${id}`, status: "seed", source: "human", by: "admin", open_questions: 0, questions: 0, items: 0,
  created: `2026-11-2${id}T10:00:00Z`, updated: "2026-11-28T10:00:00Z", ...over,
});
const IDEAS = [
  idea(1, { title: "Teams of agents", status: "exploring", open_questions: 1, questions: 2, by: "lead-1" }),
  idea(2, { title: "A brainstorm mode" }),
  idea(3, { title: "Dropped one", status: "dropped" }),
];
const COUNTS = { seed: 1, exploring: 1, shaped: 0, promoted: 0, parked: 0, dropped: 1 };
const question = (number: number, over: Partial<IdeaQuestion> = {}): IdeaQuestion => ({
  id: 10 + number, number, text: `Question text ${number}`, suggestion: "", status: "open", answer: "", answered_by: "", answered_at: null,
  relayed: false, withdraw_reason: "", created: "2026-11-28T10:00:00Z", ...over,
});
const DETAIL: IdeaDetail = {
  ...idea(1, { title: "Teams of agents", status: "exploring", open_questions: 1, by: "lead-1" }),
  words: "What if agents worked **in teams**?",
  body: "## Shape\n\nA lead and its members.",
  drop_reason: "",
  added_by_user: "admin",
  refs: ["backlog/teams.md"],
  conversation: { id: 77, session_id: "abc", provider: "claude" },
  moment: "2026-11-28T09:12:00Z",
  links: {
    depends_on: [{ id: 2, title: "A brainstorm mode", status: "seed" }],
    alternative_to: [],
    part_of: [],
    parts: [],
    depended_on_by: [{ id: 5, title: "Team dashboards", status: "seed" }],
  },
  questions: [
    question(1, { status: "answered", answer: "Yes, **two** at most.", answered_by: "manager-2 for admin", answered_at: "2026-11-28T11:00:00Z", relayed: true }),
    question(2, { text: "Who holds the lead seat?", suggestion: "The *oldest* session." }),
  ],
  items: [{ id: 41, title: "Teams: the seat", status: "new" }],
};

const setUp = (who: "staff" | "anonymous") => {
  vi.mocked(authApi.getSession).mockResolvedValue({ authenticated: who === "staff", username: who === "staff" ? "admin" : "",
    is_staff: who === "staff", instance: null, station: "pc1", main_url: "" });
  vi.mocked(workspace.getProject).mockResolvedValue(PROJECT);
  vi.mocked(workspace.listProjects).mockResolvedValue([PROJECT]);
  vi.mocked(ideasApi.listIdeas).mockResolvedValue({ ideas: IDEAS, counts: COUNTS });
  vi.mocked(ideasApi.getIdea).mockResolvedValue(DETAIL);
  vi.mocked(ideasApi.listWaitingQuestions).mockResolvedValue({ questions: [], count: 0 });
};

beforeEach(() => vi.clearAllMocks());

describe("a project's ideas", () => {
  it("lists the ideas, counts them per status, filters by status and searches", async () => {
    setUp("anonymous");
    renderApp("/projects/cta/ideas");
    const table = await screen.findByTestId("ideas-list");
    expect(await within(table).findByText("Teams of agents")).toBeInTheDocument();
    expect(within(table).getByText("lead-1")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Ideas" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByTestId("ideas-count-dropped")).toHaveTextContent("1");
    // Signed out: adding is off, with the hint.
    expect(screen.getByTestId("ideas-add")).toBeDisabled();
    expect(screen.getByTestId("ideas-sign-in-hint")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("ideas-count-exploring-open"));
    await waitFor(() => expect(ideasApi.listIdeas).toHaveBeenLastCalledWith("cta", { status: "exploring" }));
    await userEvent.type(screen.getByRole("searchbox", { name: "Search" }), "t");
    await waitFor(() => expect(ideasApi.listIdeas).toHaveBeenLastCalledWith("cta", { status: "exploring", q: "t" }));
    await expectNoAxeViolations(document.documentElement);
  });

  it("adds an idea with its words, design, refs and a link", async () => {
    setUp("staff");
    vi.mocked(ideasApi.addIdea).mockResolvedValue({ ...DETAIL, id: 9, title: "New one" });
    vi.mocked(ideasApi.editIdea).mockResolvedValue({ ...DETAIL, id: 9, title: "New one" });
    renderApp("/projects/cta/ideas");
    await userEvent.click(await screen.findByTestId("ideas-add"));
    const dialog = screen.getByRole("dialog", { name: "Add an idea" });
    await pasteInto(within(dialog).getByRole("textbox", { name: "Title" }), "New one");
    await pasteInto(within(dialog).getByRole("textbox", { name: "In your words" }), "What if?");
    await pasteInto(within(dialog).getByRole("textbox", { name: "The design" }), "A plan.");
    await pasteInto(within(dialog).getByRole("textbox", { name: "Refs" }), "JSW-52");
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Depends on" }));
    await userEvent.click(await screen.findByRole("option", { name: "#2 A brainstorm mode" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Add" }));
    await waitFor(() => expect(ideasApi.addIdea).toHaveBeenCalledWith("cta", { title: "New one", words: "What if?", body: "A plan.", refs: ["JSW-52"] }));
    await waitFor(() => expect(ideasApi.editIdea).toHaveBeenCalledWith("cta", 9, { links: { depends_on: [2], alternative_to: [], part_of: [] } }));
    await waitFor(() => expect(ideasApi.getIdea).toHaveBeenCalledWith("cta", 9));
  });

  it("opens an idea's panel: the words quoted, the design, its links both ways, its conversation at its moment, its items", async () => {
    setUp("anonymous");
    renderApp("/projects/cta/ideas?idea=1");
    const panel = await screen.findByTestId("idea");
    expect(await within(panel).findByTestId("idea-words")).toHaveTextContent("What if agents worked in teams?");
    expect(within(panel).getByRole("heading", { name: "Shape" })).toBeInTheDocument();
    expect(within(panel).getByTestId("idea-links-depends_on")).toHaveTextContent("Depends on: A brainstorm mode");
    expect(within(panel).getByTestId("idea-links-depended_on_by")).toHaveTextContent("Depended on by: Team dashboards");
    expect(within(panel).getByTestId("idea-conversation")).toHaveAttribute("href", "/projects/cta/conversations/77?moment=2026-11-28T09%3A12%3A00Z");
    expect(within(panel).getByTestId("idea-item-41")).toHaveAttribute("href", "/projects/cta/backlog?item=41");
    // Signed out: the actions are off.
    expect(within(panel).getByTestId("idea-promote")).toBeDisabled();
    // A linked idea opens in its place.
    await userEvent.click(within(panel).getByTestId("idea-idea-2"));
    await waitFor(() => expect(ideasApi.getIdea).toHaveBeenLastCalledWith("cta", 2));
    await expectNoAxeViolations(document.documentElement);
  });

  it("shows the questions, their answers with who, when and relayed, and answers an open one", async () => {
    setUp("staff");
    vi.mocked(ideasApi.answerIdeaQuestion).mockResolvedValue(question(2, { status: "answered", answer: "Me." }));
    renderApp("/projects/cta/ideas?idea=1");
    const panel = await screen.findByTestId("idea");
    await userEvent.click(await within(panel).findByRole("tab", { name: "Questions (1 open)" }));
    expect(within(panel).getByTestId("idea-question-1-answered-by")).toHaveTextContent("Answered by manager-2 for admin");
    expect(within(panel).getByTestId("idea-question-1-relayed")).toHaveTextContent("Relayed from a chat");
    expect(within(panel).getByTestId("idea-question-2-suggestion")).toHaveTextContent("The oldest session.");
    const open = within(panel).getByTestId("idea-question-2");
    expect(within(open).getByRole("button", { name: "Answer" })).toBeDisabled();
    await userEvent.type(within(open).getByRole("textbox", { name: "Your answer" }), "Me.");
    await userEvent.click(within(open).getByRole("button", { name: "Answer" }));
    await waitFor(() => expect(ideasApi.answerIdeaQuestion).toHaveBeenCalledWith("cta", 1, 2, "Me."));
    await waitFor(() => expect(ideasApi.getIdea).toHaveBeenCalledTimes(2));
  });

  it("shows an answer's refusal on its question", async () => {
    setUp("staff");
    vi.mocked(ideasApi.answerIdeaQuestion).mockRejectedValue(new ApiError(409, "409", { error: "question 2 is not open" }));
    renderApp("/projects/cta/ideas?idea=1");
    const panel = await screen.findByTestId("idea");
    await userEvent.click(await within(panel).findByRole("tab", { name: "Questions (1 open)" }));
    const open = within(panel).getByTestId("idea-question-2");
    await userEvent.type(within(open).getByRole("textbox", { name: "Your answer" }), "Me.");
    await userEvent.click(within(open).getByRole("button", { name: "Answer" }));
    expect(await within(open).findByTestId("idea-question-2-refused")).toHaveTextContent("question 2 is not open");
    expect(within(open).getByRole("textbox", { name: "Your answer" })).toHaveValue("Me.");
  });

  it("adds a question, and withdraws an open one with a reason", async () => {
    setUp("staff");
    vi.mocked(ideasApi.addIdeaQuestion).mockResolvedValue(question(3));
    vi.mocked(ideasApi.withdrawIdeaQuestion).mockResolvedValue(question(2, { status: "withdrawn", withdraw_reason: "moot" }));
    renderApp("/projects/cta/ideas?idea=1");
    const panel = await screen.findByTestId("idea");
    await userEvent.click(await within(panel).findByRole("tab", { name: "Questions (1 open)" }));
    await userEvent.click(within(panel).getByTestId("idea-add-question"));
    const dialog = screen.getByRole("dialog", { name: "Add a question" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: "The question" }), "How many?");
    await userEvent.type(within(dialog).getByRole("textbox", { name: "A suggested answer" }), "Two.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add" }));
    await waitFor(() => expect(ideasApi.addIdeaQuestion).toHaveBeenCalledWith("cta", 1, "How many?", "Two."));
    await userEvent.click(within(panel).getByTestId("idea-question-2-withdraw"));
    const withdraw = screen.getByRole("dialog", { name: "Withdraw question 2" });
    await userEvent.type(within(withdraw).getByRole("textbox", { name: "Why (optional)" }), "moot");
    await userEvent.click(within(withdraw).getByRole("button", { name: "Withdraw" }));
    await waitFor(() => expect(ideasApi.withdrawIdeaQuestion).toHaveBeenCalledWith("cta", 1, 2, "moot"));
  });

  it("drops an idea only with a reason", async () => {
    setUp("staff");
    vi.mocked(ideasApi.setIdeaStatus).mockResolvedValue({ ...DETAIL, status: "dropped", drop_reason: "covered by JSW-52" });
    renderApp("/projects/cta/ideas?idea=1");
    const panel = await screen.findByTestId("idea");
    await userEvent.click(await within(panel).findByTestId("idea-status"));
    const dialog = screen.getByRole("dialog", { name: "Change the idea's status" });
    await userEvent.click(within(dialog).getByRole("combobox", { name: "To" }));
    // Promoted is promote's, and the idea's own status isn't offered.
    expect(screen.queryByRole("option", { name: "Promoted" })).not.toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "Exploring" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("option", { name: "Dropped" }));
    expect(within(dialog).getByRole("button", { name: "Change" })).toBeDisabled();
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Why it is dropped" }), "covered by JSW-52");
    await userEvent.click(within(dialog).getByRole("button", { name: "Change" }));
    await waitFor(() => expect(ideasApi.setIdeaStatus).toHaveBeenCalledWith("cta", 1, "dropped", "covered by JSW-52"));
  });

  it("shows a status change's refusal in the panel", async () => {
    setUp("staff");
    vi.mocked(ideasApi.setIdeaStatus).mockRejectedValue(new ApiError(409, "409", { error: "a promoted idea's status doesn't change" }));
    renderApp("/projects/cta/ideas?idea=1");
    const panel = await screen.findByTestId("idea");
    await userEvent.click(await within(panel).findByTestId("idea-status"));
    const dialog = screen.getByRole("dialog", { name: "Change the idea's status" });
    await userEvent.click(within(dialog).getByRole("combobox", { name: "To" }));
    await userEvent.click(screen.getByRole("option", { name: "Parked" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Change" }));
    await waitFor(() => expect(ideasApi.setIdeaStatus).toHaveBeenCalledWith("cta", 1, "parked", undefined));
    expect(await within(panel).findByTestId("idea-refused")).toHaveTextContent("a promoted idea's status doesn't change");
  });

  it("edits an idea, its links replacing the old ones", async () => {
    setUp("staff");
    vi.mocked(ideasApi.editIdea).mockResolvedValue({ ...DETAIL, title: "Teams" });
    renderApp("/projects/cta/ideas?idea=1");
    const panel = await screen.findByTestId("idea");
    await userEvent.click(await within(panel).findByTestId("idea-edit"));
    const dialog = screen.getByRole("dialog", { name: "Edit the idea" });
    const title = within(dialog).getByRole("textbox", { name: "Title" });
    await userEvent.clear(title);
    await userEvent.type(title, "Teams");
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Part of" }));
    await userEvent.click(await screen.findByRole("option", { name: "#3 Dropped one" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(ideasApi.editIdea).toHaveBeenCalledWith("cta", 1, {
      title: "Teams", words: DETAIL.words, body: DETAIL.body, refs: ["backlog/teams.md"],
      links: { depends_on: [2], alternative_to: [], part_of: [3] },
    }));
  });

  it("promotes an idea into items, the first filled from it, one added and one taken out", async () => {
    setUp("staff");
    vi.mocked(ideasApi.promoteIdea).mockResolvedValue({ ...DETAIL, status: "promoted" });
    renderApp("/projects/cta/ideas?idea=1");
    const panel = await screen.findByTestId("idea");
    await userEvent.click(await within(panel).findByTestId("idea-promote"));
    const dialog = screen.getByRole("dialog", { name: "Promote into backlog items" });
    expect(within(dialog).getByTestId("idea-promote-dialog-title-0")).toHaveValue("Teams of agents");
    expect(within(dialog).getByTestId("idea-promote-dialog-what-0")).toHaveValue(`${DETAIL.words}\n\n${DETAIL.body}`);
    await userEvent.click(within(dialog).getByTestId("idea-promote-dialog-add"));
    await userEvent.click(within(dialog).getByTestId("idea-promote-dialog-add"));
    // An empty title holds the promote.
    expect(within(dialog).getByRole("button", { name: "Promote into 3 items" })).toBeDisabled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Take item 3 out" }));
    await userEvent.type(within(dialog).getByTestId("idea-promote-dialog-title-1"), "Teams: the dashboard");
    await userEvent.click(within(dialog).getByRole("button", { name: "Promote into 2 items" }));
    await waitFor(() => expect(ideasApi.promoteIdea).toHaveBeenCalledWith("cta", 1, [
      { title: "Teams of agents", what: `${DETAIL.words}\n\n${DETAIL.body}`, why: "", urgency: "soon", impact: "medium" },
      { title: "Teams: the dashboard", what: "", why: "", urgency: "soon", impact: "medium" },
    ]));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Promote into backlog items" })).not.toBeInTheDocument());
  });

  it("keeps the promote dialog open with the server's refusal", async () => {
    setUp("staff");
    vi.mocked(ideasApi.promoteIdea).mockRejectedValue(new ApiError(409, "409", { error: "a dropped idea isn't promoted" }));
    renderApp("/projects/cta/ideas?idea=1");
    const panel = await screen.findByTestId("idea");
    await userEvent.click(await within(panel).findByTestId("idea-promote"));
    const dialog = screen.getByRole("dialog", { name: "Promote into backlog items" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Promote into 1 item" }));
    expect(await within(dialog).findByTestId("idea-promote-dialog-error")).toHaveTextContent("a dropped idea isn't promoted");
  });

  it("reads the list and the open panel again on the project's idea events (JSW-42)", async () => {
    installEventSource();
    setUp("anonymous");
    renderApp("/projects/cta/ideas?idea=1");
    await screen.findByTestId("idea-words");
    const stream = openEventStream();
    const lists = vi.mocked(ideasApi.listIdeas).mock.calls.length;
    const details = vi.mocked(ideasApi.getIdea).mock.calls.length;
    // Another project's: nothing.
    stream.send(appEvent({ type: "idea.added", project_slug: "other", subject_type: "Idea", subject_id: 8 }));
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(ideasApi.listIdeas).toHaveBeenCalledTimes(lists);
    // Another idea of this project's: the list, not the panel.
    stream.send(appEvent({ type: "idea.added", project_slug: "cta", subject_type: "Idea", subject_id: 8 }));
    await waitFor(() => expect(ideasApi.listIdeas).toHaveBeenCalledTimes(lists + 1));
    expect(ideasApi.getIdea).toHaveBeenCalledTimes(details);
    vi.mocked(ideasApi.getIdea).mockResolvedValue({ ...DETAIL, title: "Teams, renamed" });
    stream.send(appEvent({ type: "idea.edited", project_slug: "cta", subject_type: "Idea", subject_id: 1, payload: { fields: ["title"] } }));
    expect(await within(screen.getByTestId("idea")).findByText("Teams, renamed")).toBeInTheDocument();
  });

  it("reads in Hebrew", async () => {
    await i18n.changeLanguage("he");
    setUp("anonymous");
    renderApp("/projects/cta/ideas?idea=1");
    expect(await screen.findByRole("tab", { name: "רעיונות" })).toHaveAttribute("aria-selected", "true");
    expect(await within(await screen.findByTestId("idea")).findByText("תלוי ב:", { exact: false })).toBeInTheDocument();
  });
});
