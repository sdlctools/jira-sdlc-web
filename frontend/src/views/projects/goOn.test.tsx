/** The one way on of a run that stopped (JSW-177): what its panel says and offers, by the server's `go_on`. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";

import { ApiError } from "../../api/client";
import type { RunStream, SessionRoom, SetupRun } from "../../api/setup";
import i18n from "../../i18n";
import AppThemeWithLang from "../../theme/AppThemeWithLang";
import { expectNoAxeViolations } from "../../test/axe";
import { RUN_DEFAULTS, served } from "../../test/runs";

vi.mock("../../api/setup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/setup")>()), getRunStream: vi.fn(), continueRun: vi.fn(), resumeRun: vi.fn(), reviseRun: vi.fn(),
}));
vi.mock("../../api/profiles", async (importOriginal) => ({ ...(await importOriginal<typeof import("../../api/profiles")>()), getProfiles: vi.fn(() => new Promise(() => undefined)) }));
import * as setup from "../../api/setup";
import RunStopped from "./RunStopped";
import SkillRunPanel, { type SkillReviseTexts, type SkillRunTexts } from "./SkillRunPanel";

const ago = (hours: number) => new Date(Date.now() - hours * 3600_000).toISOString();
const AT = ago(1);
const run = (over: Partial<SetupRun> = {}): SetupRun => served({
  id: 9, kind: "executor", status: "done", requested_by: "s", note: "", created: AT, started: AT, finished: AT, session_id: "5e1d", exit_code: 0,
  outcome: "", marker: "", pr_url: "", cost_usd: 1.5, error: "", waiting: 0, revises: null, revisable: true, issue_key: "APP-7",
  checkout_path: "/w/worktree-APP-7", instance: 5, issue_keys: [], landing_review: null, profile: null, model: "", effort: "", ...RUN_DEFAULTS, ...over,
} as SetupRun);
const cancelled = (over: Partial<SetupRun> = {}) => run({ status: "cancelled", error: "cancelled by ada", cancelled_by: "ada", exit_code: null, ...over });
const TEXTS = {
  title: "Executor", intro: "", none: "", run: "Run", confirmTitle: "Run it?", confirm: "", confirmButton: "Run it", inputLabel: "Note", inputHelp: "",
  inputRequired: false, noteShown: (n: string) => n, cancelConfirm: "", revise: "Ask for changes", reviseTitle: "", reviseIntro: "", reviseButton: "", changesLabel: "",
} satisfies SkillRunTexts & SkillReviseTexts;
const LITTLE: SessionRoom = { state: "little", context: 850_000, limit: 900_000 } as SessionRoom;

const panel = (shown: SetupRun, over: Partial<Parameters<typeof SkillRunPanel>[0]> = {}) => {
  vi.mocked(setup.getRunStream).mockImplementation(async (_slug, id) => {
    const of = id === shown.id ? shown : run({ id, status: "queued", started: null, finished: null, revises: shown.id, continues: true });
    return { entries: [], offset: 0, lines: 0, status: of.status, run: of, asks: [] } as unknown as RunStream;
  });
  const onChanged = vi.fn();
  render(
    <AppThemeWithLang><MemoryRouter>
      <SkillRunPanel slug="app" initial={shown} source={{ start: vi.fn() }} texts={TEXTS} role="executor" staff onChanged={onChanged} testId="run" {...(over as object)} />
    </MemoryRouter></AppThemeWithLang>,
  );
  return onChanged;
};
const names = () => within(screen.getByTestId("run")).getAllByRole("button").map((b) => b.textContent);
const queues = (id: number) => vi.mocked(setup.continueRun).mockResolvedValue(run({ id, status: "queued", started: null, finished: null, revises: 9, continues: true }));

beforeEach(() => vi.clearAllMocks());
afterEach(async () => { await i18n.changeLanguage("en"); });

describe("a run that stopped, and its one way on (JSW-177)", () => {
  it("a cancelled one says who stopped it, and what may still run; no error, no other question", async () => {
    panel(cancelled());
    const box = await screen.findByTestId("run-stopped");
    expect(within(box).getByTestId("run-stopped-why")).toHaveTextContent("Cancelled by ada.");
    expect(within(box).getByTestId("run-stopped-background")).toHaveTextContent("A command it had running in the background may still run, above all one it had detached");
    expect(screen.queryByTestId("run-error")).toBeNull();
    expect(names()).toEqual(["Continue", "Start fresh…"]);  // no "Ask for changes", no second start
    await expectNoAxeViolations(screen.getByTestId("run"));
  });

  it.each(["", "The tests are in tests/unit now."])("Continue sends what is written, or nothing: %j", async (written) => {
    queues(10);
    const onChanged = panel(cancelled());
    const user = userEvent.setup();
    const box = await screen.findByTestId("run-stopped");
    if (written !== "") await user.type(within(box).getByRole("textbox", { name: "A message for it (optional)" }), written);
    await user.click(within(box).getByRole("button", { name: "Continue" }));
    expect(setup.continueRun).toHaveBeenCalledExactlyOnceWith("app", 9, written);
    expect(setup.reviseRun).not.toHaveBeenCalled();
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByTestId("run-stopped")).toBeNull());  // the run that goes on takes its place
    expect(screen.getByTestId("run-revises")).toHaveTextContent("Carries on run 9");
  });

  it("a failed one says why once, under its own name, and goes on too", async () => {
    panel(run({ status: "failed", error: "exit 1: API Error", exit_code: 1 }));
    expect(await screen.findByTestId("run-stopped-why")).toHaveTextContent("Its conversation is kept, so it can go on from where it stopped.");
    expect(screen.getByTestId("run-error")).toHaveTextContent("The run failed");
    expect(screen.getByTestId("run-error")).toHaveTextContent("exit 1: API Error");
    expect(within(screen.getByTestId("run-stopped")).getByRole("button", { name: "Continue" })).toBeEnabled();
  });

  it("one that never started names the run that goes on, and holds what it never said in the field", async () => {
    queues(11);
    panel(run({ id: 10, status: "failed", started: null, session_id: "", exit_code: null, note: "Use the new API.", revises: 9, continues: true,
      error: "Dagster couldn't start it: it tried 3 times, and the last try ended with: ImportError: no module", go_on: { from: 9, how: "continue", refused: "" } }));
    const box = await screen.findByTestId("run-stopped");
    expect(within(box).getByTestId("run-stopped-why")).toHaveTextContent("It ended before it began, so it changed nothing: run 9 is what goes on.");
    expect(within(box).queryByTestId("run-stopped-background")).toBeNull();  // nothing of it ever ran
    expect(screen.getByTestId("run-error")).toHaveTextContent("The run never started");
    expect(screen.getByTestId("run-error")).toHaveTextContent("it tried 3 times");
    expect(within(box).getByRole("textbox")).toHaveValue("Use the new API.");
    await userEvent.click(within(box).getByRole("button", { name: "Continue" }));
    expect(setup.continueRun).toHaveBeenCalledWith("app", 10, "Use the new API.");
  });

  it("a cancelled resume leaves the usage limit's own way on: Resume, or now, with no message", async () => {
    vi.mocked(setup.resumeRun).mockResolvedValue(run({ id: 11, status: "queued", started: null, finished: null, revises: 9 }));
    panel(cancelled({ id: 10, started: null, session_id: "", revises: 9, limit_resume: true, note: "You stopped on the usage limit.",
      go_on: { from: 9, how: "resume", refused: "" } }));
    const box = await screen.findByTestId("run-stopped");
    expect(within(box).queryByRole("textbox")).toBeNull();
    await userEvent.click(within(box).getByRole("button", { name: "Resume now" }));
    expect(setup.resumeRun).toHaveBeenCalledWith("app", 10, true);
  });

  it("says why it can't go on, in the server's words, with no button that would be refused", async () => {
    panel(cancelled({ revisable: false, go_on: { from: 9, how: "continue", refused: "run 12 came after run 9: go on from that one" } }));
    const box = await screen.findByTestId("run-stopped");
    expect(within(box).getByTestId("run-stopped-cant")).toHaveTextContent("run 12 came after run 9: go on from that one");
    expect(within(box).queryByRole("button", { name: "Continue" })).toBeNull();
  });

  it("keeps what was written when the app refuses", async () => {
    vi.mocked(setup.continueRun).mockRejectedValue(new ApiError(400, "busy", { error: "a landing of APP-7 is running in this worktree (landing 3): wait for it to end" }));
    panel(cancelled());
    const field = within(await screen.findByTestId("run-stopped")).getByRole("textbox");
    await userEvent.type(field, "Go on");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByTestId("run-refused")).toHaveTextContent("a landing of APP-7 is running in this worktree");
    expect(field).toHaveValue("Go on");
  });

  it("with little room left says so beside the button, and the press says that it was said", async () => {
    queues(10);
    panel(cancelled({ room: LITTLE }));
    expect(await screen.findByTestId("run-stopped-room")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(setup.continueRun).toHaveBeenCalledWith("app", 9, "", { little_room: true });
  });

  it("is still stopping until its process has ended: no way on yet, and no second stop", async () => {
    panel(cancelled({ finished: null, revisable: false, go_on: { from: null, how: "start", refused: "run 9 is still stopping: try again in a few seconds" } }));
    expect(await screen.findByTestId("run-meta")).toHaveTextContent("Ending…");
    expect(screen.queryByTestId("run-stopped")).toBeNull();
    expect(within(screen.getByTestId("run")).queryAllByRole("button", { name: /Continue|Stop the run|^Run$/ })).toEqual([]);
  });

  it("a run that finished takes changes, as before", async () => {
    panel(run());
    expect(await screen.findByTestId("run-revise")).toBeEnabled();
    expect(screen.queryByTestId("run-stopped")).toBeNull();
  });

  it.each([
    ["ended two days ago", { finished: ago(48) }],
    ["can't go on: its worktree was wiped", { revisable: false, go_on: { from: 9, how: "continue" as const, refused: "wiped by ada: this instance is kept read-only" } }],
  ])("says nothing of commands in the background of one that %s", async (_what, over) => {
    panel(cancelled(over));
    expect(await screen.findByTestId("run-stopped")).toBeInTheDocument();
    expect(screen.queryByTestId("run-stopped-background")).toBeNull();
  });

  it.each([[1, 1], [48, 0]])("the usage limit's notice says it of one that ended %i hours ago: %i", async (hours, times) => {
    panel(run({ status: "failed", outcome: "limit_stopped", resumable: true, finished: ago(hours), limit: { window: "seven_day", resets_at: null } }));
    await screen.findByTestId("run-limit");
    expect(screen.queryAllByTestId("run-limit-background")).toHaveLength(times);
  });

  const LONG_AGO = { ended: ago(24 * 40), days: 40, issue_done: "", request_failed: null };

  it("one that ended long ago is asked about once: when it ended, and that its issue is Done", async () => {
    queues(10);
    panel(cancelled({ finished: LONG_AGO.ended, ended_long_ago: { ...LONG_AGO, issue_done: "APP-7" } }));
    const user = userEvent.setup();
    const box = await screen.findByTestId("run-stopped");
    await user.type(within(box).getByRole("textbox"), "Go on");
    await user.click(within(box).getByRole("button", { name: "Continue" }));
    const dialog = await screen.findByRole("dialog", { name: "Go on with it after all this time?" });
    expect(dialog).toHaveTextContent(/It ended .+, 40 days ago\. Its issue APP-7 is Done\./);
    await expectNoAxeViolations(dialog);
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(setup.continueRun).not.toHaveBeenCalled();
    expect(within(box).getByRole("textbox")).toHaveValue("Go on");  // nothing is lost by thinking it over
    await user.click(within(box).getByRole("button", { name: "Continue" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Go on" }));
    expect(setup.continueRun).toHaveBeenCalledExactlyOnceWith("app", 9, "Go on");
  });

  it("says that its request had failed, and asks before a Resume too", async () => {
    vi.mocked(setup.resumeRun).mockResolvedValue(run({ id: 10, status: "queued", started: null, finished: null, revises: 9 }));
    panel(run({ status: "failed", outcome: "limit_stopped", resumable: true, finished: LONG_AGO.ended, limit: { window: "seven_day", resets_at: null },
      ended_long_ago: { ...LONG_AGO, request_failed: 12 } }));
    await userEvent.click(within(await screen.findByTestId("run-limit")).getByRole("button", { name: "Resume now" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("40 days ago. Its backlog request 12 had failed: it comes back with its items.");
    expect(setup.resumeRun).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Go on" }));
    expect(setup.resumeRun).toHaveBeenCalledExactlyOnceWith("app", 9, false);
  });

  it("asks before Resume now at the usage limit, while the reset is still to come", async () => {
    vi.mocked(setup.resumeRun).mockResolvedValue(run({ id: 10, status: "queued", started: null, finished: null, revises: 9 }));
    panel(run({ status: "failed", outcome: "limit_stopped", resumable: true, finished: LONG_AGO.ended, ended_long_ago: LONG_AGO,
      limit: { window: "seven_day", resets_at: ago(-24) } }));
    await userEvent.click(within(await screen.findByTestId("run-limit")).getByRole("button", { name: "Resume now" }));
    const dialog = await screen.findByRole("dialog");
    expect(setup.resumeRun).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Go on" }));
    expect(setup.resumeRun).toHaveBeenCalledExactlyOnceWith("app", 9, true);
  });

  it.each([["Resume after the reset", false], ["Resume now", true]])("asks before an earlier run's %s", async (button, now) => {
    vi.mocked(setup.resumeRun).mockResolvedValue(run({ id: 11, status: "queued", started: null, finished: null, revises: 9 }));
    panel(cancelled({ id: 10, started: null, session_id: "", revises: 9, limit_resume: true, go_on: { from: 9, how: "resume", refused: "" }, ended_long_ago: LONG_AGO }));
    await userEvent.click(within(await screen.findByTestId("run-stopped")).getByRole("button", { name: button }));
    const dialog = await screen.findByRole("dialog");
    expect(setup.resumeRun).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Go on" }));
    expect(setup.resumeRun).toHaveBeenCalledExactlyOnceWith("app", 10, now);
  });

  it("a question that was open when somebody else went on with the run doesn't open again when that one stops", async () => {
    const old = cancelled({ finished: LONG_AGO.ended, ended_long_ago: LONG_AGO });
    const taken = { ...old, revisable: false, ended_long_ago: null, go_on: { from: 9, how: "continue" as const, refused: "run 10 goes on here already: it is queued" } };
    const onContinue = vi.fn();
    const box = (shown: SetupRun) => (
      <AppThemeWithLang><RunStopped run={shown} acts off={false} message="" onMessage={vi.fn()} onContinue={onContinue} onResume={vi.fn()} testId="box" /></AppThemeWithLang>
    );
    const { rerender } = render(box(old));
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    await screen.findByRole("dialog");
    rerender(box(taken));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    rerender(box(old));
    expect(screen.queryByRole("dialog")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));  // and a new press asks as before
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Go on" }));
    expect(onContinue).toHaveBeenCalledOnce();
  });

  it.each([
    ["en", 1, "a day ago."], ["en", 2, "2 days ago."], ["he", 1, "לפני יום אחד."], ["he", 2, "לפני יומיים."], ["he", 40, "לפני 40 ימים."],
  ])("says how long ago in its language's own words: %s, %i", async (language, days, words) => {
    await i18n.changeLanguage(language);
    panel(cancelled({ finished: ago(24 * days + 1), ended_long_ago: { ...LONG_AGO, ended: ago(24 * days + 1), days } }));
    await userEvent.click(await screen.findByTestId("run-stopped-continue"));
    expect((await screen.findByRole("dialog")).textContent).toContain(`, ${words}`);
  });

  it("offers nothing where the run is history, and still says what happened", async () => {
    panel(cancelled(), { readOnly: true });
    const box = await screen.findByTestId("run-stopped");
    expect(box).toHaveTextContent("Cancelled by ada.");
    expect(within(box).queryByRole("button")).toBeNull();
  });

  it("reads in Hebrew", async () => {
    await i18n.changeLanguage("he");
    panel(cancelled());
    const box = await screen.findByTestId("run-stopped");
    expect(box).toHaveTextContent("בוטלה על ידי ada.");
    expect(within(box).getByRole("button", { name: "המשך" })).toBeEnabled();
  });
});
