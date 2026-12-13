import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApiError } from "../../api/client";
import type { Conversation, ConversationTranscript, Project, TranscriptEntry } from "../../api/types";
import AppThemeWithLang from "../../theme/AppThemeWithLang";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";
import TranscriptView from "../shared/TranscriptView";
import { joinResults } from "../shared/transcriptRows";

vi.mock("../../api/auth", () => ({ getSession: vi.fn(async () => ({ authenticated: false, username: "", is_staff: false, instance: null, station: "pc1", main_url: "" })), login: vi.fn(), logout: vi.fn() }));
vi.mock("../../api/workspace", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/workspace")>()),
  getProject: vi.fn(),
  listProjects: vi.fn(),
  getConversation: vi.fn(),
  getConversationTranscript: vi.fn(),
}));
vi.mock("mermaid", () => ({ default: { initialize: vi.fn(), parse: vi.fn(async () => ({})), render: vi.fn(async () => ({ svg: "<svg></svg>" })) } }));
import * as workspace from "../../api/workspace";

const ENTRIES: TranscriptEntry[] = [
  { kind: "system", text: "session 1b2c · claude-opus" },
  { kind: "user", text: "/stack:survey" },
  { kind: "thinking", text: "Read the repo first." },
  { kind: "text", text: "Reading the **repo**:\n\n| a | b |\n|---|---|\n| 1 | 2 |" },
  { kind: "tool", id: "t1", name: "Bash", summary: "git status", input: '{\n "command": "git status"\n}' },
  { kind: "tool", id: "t2", name: "Read", summary: "/repo/README.md", input: "{}" },
  { kind: "tool_result", id: "t1", is_error: true, text: "fatal: not a git repository" },
  { kind: "text", text: "a subagent", sidechain: true },
  { kind: "tool_result", id: "nope", is_error: false, text: "an orphan result" },
  { kind: "note", text: "Asked the human: Move to Done?" },
  { kind: "result", text: "Its PR: https://github.com/o/r/pull/7\n\nSURVEY WRITTEN stack/survey", is_error: false, cost_usd: 0.4, turns: 9 },
];

const renderView = (props: Partial<Parameters<typeof TranscriptView>[0]> = {}) =>
  render(
    <AppThemeWithLang>
      <TranscriptView entries={ENTRIES} label="Transcript" emptyText="Nothing" testId="tv" {...props} />
    </AppThemeWithLang>,
  );

describe("the transcript viewer", () => {
  it("joins each result to its call, folds input, output and thinking, and draws text as Markdown", async () => {
    renderView();
    const list = screen.getByRole("list", { name: "Transcript" });
    const rows = within(list).getAllByRole("listitem").filter((li) => li.parentElement === list);
    expect(rows.map((r) => r.dataset.kind)).toEqual(["system", "user", "thinking", "text", "tool", "tool", "text", "tool_result", "note", "result"]);
    const bash = rows[4];
    expect(bash).toHaveTextContent("Bash git status");
    expect(bash).toHaveTextContent("failed");
    expect(within(bash).getByText("Error").tagName).toBe("SUMMARY");
    expect(within(bash).getByText("fatal: not a git repository").closest("pre")).toHaveAttribute("dir", "ltr");
    expect(rows[5]).toHaveTextContent("no output");  // a call whose result never came, the run over
    expect(within(rows[3]).getByRole("table")).toBeInTheDocument();
    expect(within(rows[3]).getByText("repo").tagName).toBe("STRONG");
    expect(within(rows[2]).getByText("Thinking").tagName).toBe("SUMMARY");
    expect(rows[6]).toHaveAttribute("data-sidechain", "true");  // drawn indented: a subagent's
    expect(rows[3]).not.toHaveAttribute("data-sidechain");
    expect(within(rows[9]).getByRole("link", { name: "https://github.com/o/r/pull/7" })).toHaveAttribute("rel", "noreferrer");
    await expectNoAxeViolations(list);
  });

  it("says a call is running while the run goes on, folds a long message, and draws what goes under a call", async () => {
    const long = "x".repeat(1500);
    renderView({
      live: true,
      entries: [{ kind: "user", text: long }, { kind: "tool", id: "q", name: "AskUserQuestion", summary: "{}" }],
      afterTool: (id) => <span data-testid="after">{`decided ${id}`}</span>,
    });
    expect(screen.getByText("running…")).toBeInTheDocument();
    expect(screen.getByTestId("after")).toHaveTextContent("decided q");
    const user = screen.getByTestId("tv-0-user");
    expect(user.textContent!.length).toBeLessThan(1300);
    await userEvent.click(within(user).getByRole("button", { name: "Show all (1500 characters)" }));
    expect(user).toHaveTextContent(long);
  });

  it("doesn't repeat the last message at the end, but keeps an end that says something else", () => {
    const end = (text: string) => ({ kind: "result" as const, text, is_error: false, cost_usd: null, turns: 3 });
    const same = joinResults([{ kind: "text", text: "Done.\n\nSTACK SKIPPED u" }, end("Done.\n\nSTACK SKIPPED u")]);
    expect(same[1].entry).toMatchObject({ kind: "result", text: "" });
    const other = joinResults([{ kind: "text", text: "Working." }, end("Done.")]);
    expect(other[1].entry).toMatchObject({ kind: "result", text: "Done." });
  });

  it("says when there is nothing, and keeps results of unknown calls", () => {
    renderView({ entries: [] });
    expect(screen.getByTestId("tv-empty")).toHaveTextContent("Nothing");
    expect(joinResults([{ kind: "tool_result", id: "x", is_error: false, text: "t" }])).toHaveLength(1);
  });
});

const PROJECT = {
  id: 1, slug: "demo", name: "Demo", repo_path: "/src/demo", jira_key: "DEM", jira_url: "", statuses: [], kind: "single", members: [],
  remote: "", default_base_branch: "development", production_branch: "main", current_branch: "development", tip_sha: "", commit_count: 0,
  collects_conversations: true, imported_at: null, synced_at: null, jira_synced_at: null, jira_full_synced_at: null,
  conversations_synced_at: null, counts: { commits: 0, issues: 0, conversations: 1, branches: 0, worktrees: 0 },
} as Project;

const CONVERSATION = {
  id: 9, project: "demo", provider: "claude-code", session_id: "c863c792-3ee9", skill: "survey", issue_key: "DEM-4",
  first_ts: "2026-11-25T23:58:00Z",
} as Conversation;

describe("a conversation's page", () => {
  it("shows its skill, session and issue, then its transcript, and says when it was cut", async () => {
    vi.mocked(workspace.getConversation).mockResolvedValue(CONVERSATION);
    const found: ConversationTranscript = { entries: ENTRIES, total: 6000, truncated: true, provider: "claude-code", session_id: "c863c792-3ee9" };
    vi.mocked(workspace.getConversationTranscript).mockResolvedValue(found);
    const { router } = renderApp("/projects/demo/conversations/9");
    expect(await screen.findByRole("heading", { level: 1, name: "survey" })).toBeInTheDocument();
    expect(screen.getByTestId("conversation-meta")).toHaveTextContent("claude-code · session c863c792");
    expect(screen.getByTestId("conversation-meta")).toHaveTextContent("DEM-4");
    expect(screen.getByTestId("conversation-truncated")).toHaveTextContent("6000 entries: the first 11 are shown");
    expect(screen.getByRole("list", { name: "The conversation's transcript" })).toBeInTheDocument();
    await waitFor(() => expect(document.title).toContain("survey"));
    expect(workspace.getConversationTranscript).toHaveBeenCalledWith(9);
    await userEvent.click(screen.getByRole("link", { name: "The project's conversations" }));
    expect(router.state.location.pathname).toBe("/projects/demo/conversations");
  });

  it("says when the conversation can't be found", async () => {
    vi.mocked(workspace.getProject).mockResolvedValue(PROJECT);
    vi.mocked(workspace.listProjects).mockResolvedValue([PROJECT]);
    vi.mocked(workspace.getConversation).mockRejectedValue(new ApiError(404, "no", null));
    vi.mocked(workspace.getConversationTranscript).mockRejectedValue(new ApiError(404, "no", null));
    renderApp("/projects/demo/conversations/404");
    expect(await screen.findByTestId("conversation-error")).toHaveTextContent("could not be loaded");
  });
});
