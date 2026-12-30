import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";

import { ApiError } from "../../api/client";
import type { RunStream, SetupRun, UnfinishedSubagent } from "../../api/setup";
import i18n from "../../i18n";
import AppThemeWithLang from "../../theme/AppThemeWithLang";
import { expectNoAxeViolations } from "../../test/axe";
import { chatTurn, playgroundChat } from "../../test/chats";

vi.mock("../../api/workspace", async (importOriginal) => ({ ...(await importOriginal<typeof import("../../api/workspace")>()), getPlaygroundChat: vi.fn() }));
vi.mock("../../api/setup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/setup")>()), getRunStream: vi.fn(), askToResumeSubagents: vi.fn(),
}));
vi.mock("../../api/profiles", async (importOriginal) => ({ ...(await importOriginal<typeof import("../../api/profiles")>()), getProfiles: vi.fn(() => new Promise(() => undefined)) }));
import * as setup from "../../api/setup";
import * as workspace from "../../api/workspace";
import PlaygroundChat from "./PlaygroundChat";
import SkillRunPanel, { type SkillReviseTexts, type SkillRunTexts } from "./SkillRunPanel";

const one = (id: string, over: Partial<UnfinishedSubagent> = {}): UnfinishedSubagent => ({ id, description: `Reader ${id}`, state: "limit", parent: "", ...over });
const TWO = [one("1"), one("2")];
const follow = (run: SetupRun): RunStream => ({ entries: [], offset: 0, lines: 0, status: run.status, run, asks: [] }) as unknown as RunStream;
const TEXTS = {
  title: "Executor", intro: "", none: "", run: "Run", confirmTitle: "", confirm: "", confirmButton: "", inputLabel: "", inputHelp: "", inputRequired: false,
  noteShown: (n: string) => n, cancelConfirm: "", revise: "Ask for changes", reviseTitle: "", reviseIntro: "", reviseButton: "", changesLabel: "",
} satisfies SkillRunTexts & SkillReviseTexts;

const show = (ui: React.ReactElement) => render(<AppThemeWithLang><MemoryRouter>{ui}</MemoryRouter></AppThemeWithLang>);
const chat = (turns: ReturnType<typeof chatTurn>[], over: Parameters<typeof playgroundChat>[1] = {}, props: Partial<Parameters<typeof PlaygroundChat>[0]> = {}) => {
  vi.mocked(workspace.getPlaygroundChat).mockResolvedValue(playgroundChat(turns, over));
  vi.mocked(setup.getRunStream).mockImplementation(async (_slug, id) => follow(turns.find((t) => t.id === id)!));
  return show(<PlaygroundChat slug="cta" instanceId={5} staff testId="chat" {...props} />);
};
const panel = (run: SetupRun, over: Partial<Parameters<typeof SkillRunPanel>[0]> = {}) => {
  vi.mocked(setup.getRunStream).mockImplementation(async (_slug, id) => follow(id === run.id ? run : { ...run, id, status: "queued", unfinished_subagents: [] }));
  const onChanged = vi.fn();
  show(<SkillRunPanel slug="cta" initial={run} source={{ start: vi.fn() }} texts={TEXTS} role="executor" staff onChanged={onChanged} testId="run" {...(over as object)} />);
  return onChanged;
};

beforeEach(() => vi.clearAllMocks());
afterEach(async () => { await i18n.changeLanguage("en"); });

describe("a turn that went on without its subagents", () => {
  it("names them on its card, by how each ended, and one press asks the session to resume those the limit stopped", async () => {
    chat([chatTurn({ unfinished_subagents: [...TWO, one("3", { state: "failed" }), one("4", { state: "lost", description: "" })] })]);
    const notice = await screen.findByTestId("chat-turn-60-unfinished");
    expect(within(notice).getByTestId("chat-turn-60-unfinished-limit")).toHaveTextContent("2 subagents stopped on the usage limit: “Reader 1”, “Reader 2”");
    expect(within(notice).getByTestId("chat-turn-60-unfinished-failed")).toHaveTextContent("1 subagent failed: “Reader 3”");
    expect(within(notice).getByTestId("chat-turn-60-unfinished-lost")).toHaveTextContent("1 subagent was cut off: “Subagent 4”");
    await expectNoAxeViolations(notice);
    vi.mocked(setup.askToResumeSubagents).mockResolvedValue(chatTurn({ id: 61 }));
    const reads = vi.mocked(workspace.getPlaygroundChat).mock.calls.length;
    await userEvent.click(within(notice).getByRole("button", { name: "Ask to resume them" }));
    expect(setup.askToResumeSubagents).toHaveBeenCalledExactlyOnceWith("cta", 60);
    await waitFor(() => expect(vi.mocked(workspace.getPlaygroundChat).mock.calls.length).toBeGreaterThan(reads));  // its new turn shows
  });

  it("offers it on an earlier turn too, and says why it was refused", async () => {
    chat([chatTurn({ unfinished_subagents: [one("1")] }), chatTurn({ id: 61, revises: 60, unfinished_subagents: [] })]);
    const notice = await screen.findByTestId("chat-turn-60-unfinished");
    expect(screen.queryByTestId("chat-turn-61-unfinished")).toBeNull();
    vi.mocked(setup.askToResumeSubagents).mockRejectedValue(new ApiError(400, "refused", { error: "none of run 60's subagents is stopped on the usage limit" }));
    await userEvent.click(within(notice).getByRole("button", { name: "Ask to resume it" }));
    expect(await within(notice).findByTestId("chat-turn-60-unfinished-refused")).toHaveTextContent("none of run 60's subagents");
  });

  it("says nothing when all finished, nor offers a press where only others failed", async () => {
    chat([chatTurn({ unfinished_subagents: [] }), chatTurn({ id: 61, revises: 60, unfinished_subagents: [one("3", { state: "stopped" })] })]);
    const notice = await screen.findByTestId("chat-turn-61-unfinished");
    expect(notice).toHaveTextContent("1 subagent was stopped: “Reader 3”");
    expect(within(notice).queryByRole("button")).toBeNull();
    expect(screen.queryByTestId("chat-turn-60-unfinished")).toBeNull();
  });

  it("leaves the press to the run's own resume when the turn stopped on the limit itself", async () => {
    chat([chatTurn({ outcome: "limit_stopped", status: "failed", reply: "", resumable: true, limit: { window: "five_hour", resets_at: null }, unfinished_subagents: TWO })]);
    const notice = await screen.findByTestId("chat-turn-60-unfinished");
    expect(notice).toHaveTextContent("When the run goes on, its session is asked to resume them.");
    expect(within(notice).queryByRole("button")).toBeNull();
    expect(screen.getByTestId("chat-turn-60-limit-resume")).toBeEnabled();
  });

  it("can't be pressed signed out or while no message can go, and isn't offered on a kept chat", async () => {
    const turns = () => [chatTurn({ unfinished_subagents: TWO })];
    const out = chat(turns(), {}, { staff: false });
    expect(await screen.findByTestId("chat-turn-60-unfinished-ask")).toBeDisabled();
    out.unmount();
    const held = chat(turns(), { refusal: "a wipe is under way" });
    expect(await screen.findByTestId("chat-turn-60-unfinished-ask")).toBeDisabled();
    held.unmount();
    chat(turns(), {}, { readOnly: true });
    expect(await screen.findByTestId("chat-turn-60-unfinished")).toHaveTextContent("“Reader 1”, “Reader 2”");
    expect(screen.queryByTestId("chat-turn-60-unfinished-ask")).toBeNull();
  });

  it("shortens a long list, and reads in Hebrew", async () => {
    await i18n.changeLanguage("he");
    chat([chatTurn({ unfinished_subagents: Array.from({ length: 9 }, (_, i) => one(String(i))) })]);
    const line = await screen.findByTestId("chat-turn-60-unfinished-limit");
    expect(line).toHaveTextContent("9 סוכני משנה נעצרו על מגבלת השימוש: “Reader 0”, “Reader 1”, “Reader 2”, “Reader 3”, “Reader 4”, “Reader 5”, ועוד 3");
  });
});

describe("a run's end", () => {
  const ended = (over: Partial<SetupRun> = {}) => chatTurn({ id: 9, kind: "executor", revisable: true, unfinished_subagents: TWO, ...over });

  it("names them, and the press shows the revision it queued", async () => {
    const onChanged = panel(ended());
    const notice = await screen.findByTestId("run-unfinished");
    expect(notice).toHaveTextContent("2 subagents stopped on the usage limit: “Reader 1”, “Reader 2”");
    vi.mocked(setup.askToResumeSubagents).mockResolvedValue(ended({ id: 10, status: "queued", unfinished_subagents: undefined }));
    await userEvent.click(within(notice).getByRole("button", { name: "Ask to resume them" }));
    expect(setup.askToResumeSubagents).toHaveBeenCalledExactlyOnceWith("cta", 9);
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByTestId("run-unfinished")).toBeNull());
  });

  it("only names them where the run is history", async () => {
    panel(ended(), { readOnly: true });
    expect(within(await screen.findByTestId("run-unfinished")).queryByRole("button")).toBeNull();
  });
});
