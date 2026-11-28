import { useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { isolateHistory } from "@codemirror/commands";
import type { EditorView } from "@codemirror/view";

import { refusalText } from "../../api/client";
import type { MergeCommand, MergeFile, MergeScreen } from "../../api/types";
import { getMergeFile, saveMergeFile } from "../../api/workspace";
import { InlineAlert } from "../../design-system/components/feedback";
import { CopyField } from "../../design-system/components/forms";
import { LoadingLine } from "../../design-system/components/states";
import { useLoad } from "../shared/useLoad";
import MergeCodeEditor from "./MergeCodeEditor";
import { hunkAt, hunkTaken, parseHunks, stepHunk, type Hunk, type Take } from "./mergeHunks";

type Props = {
  slug: string;
  instanceId: number;
  repo: string;
  path: string;
  /** Staff on the app that may act on this worktree. */
  acts: boolean;
  /** The file's repo is still mid-merge: once its merge is committed, its files are read only (the server refuses a write). */
  merging: boolean;
  /** The user's unsaved result, when there is one (kept by the screen across files). */
  draft: string | undefined;
  onDraft: (text: string | undefined) => void;
  /** The file was written and staged: the screen's new state. */
  onSaved: (state: MergeScreen) => void;
  /** Move to the next (`1`) or the previous (`-1`) file. */
  onStepFile: (step: 1 | -1) => void;
  /** Bumped when the file changed on the server (a save, a refresh): it is read again. */
  version: number;
  /** Read the screen and its files again: a file resolved in the worktree by hand then reads resolved. */
  onRefresh: () => void;
  refreshing: boolean;
  testId: string;
};

const ROWS = 12;

/**
 * **One conflicted file on the merge screen** (JSW-34): git's three stages, read only (base, ours, theirs), and the
 * result to edit, which starts as the worktree's file with git's markers. Each hunk can be taken from ours, theirs or
 * both, by its buttons or the keyboard (in the result: Alt+↓/↑ the next or previous hunk, Ctrl+Alt+1/2/3 take ours, theirs,
 * both; Alt+PageDown/PageUp the next or previous file; Ctrl+S saves the file). Saving writes the result to the worktree
 * and stages it; the server refuses one that still has a marker. A file the screen can't show (binary, a member
 * pointer, a symlink, deleted on one side, too large) says why, gives the repo's folder in the worktree and, per
 * sensible choice, the command that resolves it there (`cd <repo> && git …`, to copy); Refresh then reads it resolved. A file whose repo's merge is
 * committed already (a member saved while the next one conflicts, or a push that failed) is shown read only.
 *
 * Each pane is a CodeMirror 6 editor (`MergeCodeEditor`: line numbers, undo, search, the lines that differ from the
 * base marked), the three sides read only; the code stays left to right on a Hebrew page. The hunk actions work on the
 * editor's text, each take one change its undo reverts.
 */
export default function MergeFilePanel({ slug, instanceId, repo, path, acts: staff, merging, draft, onDraft, onSaved, onStepFile, version, onRefresh, refreshing, testId }: Props) {
  const { t } = useTranslation();
  const loaded = useLoad<MergeFile>(() => getMergeFile(slug, instanceId, repo, path), `${repo}:${path}:${version}`);
  const file = loaded.data;
  const editor = useRef<EditorView | null>(null);
  const ids = useId();
  const [current, setCurrent] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  /** Edits are possible: staff, and the repo's merge not committed yet. */
  const acts = staff && merging;

  if (file === undefined && loaded.loading) return <LoadingLine testId={`${testId}-loading`}>{t("mergeScreen.fileLoading")}</LoadingLine>;
  if (file === undefined) {
    return (
      <InlineAlert severity="error" title={t("mergeScreen.fileError")} testId={`${testId}-error`}>
        <span dir="auto">{refusalText(loaded.error)}</span>
      </InlineAlert>
    );
  }
  if (file.kind !== "text") {
    /** A choice's words: the side it keeps, by its branch; a member pointer's take names the pointer. */
    const label = (c: MergeCommand) => {
      const side = c.choice === "keep" ? c.side : c.choice === "delete" ? undefined : c.choice;
      const branch = side === undefined ? "" : file.labels[side];
      return c.pointer !== undefined && side !== undefined
        ? t(`mergeScreen.pointer.${side}`, { sha: c.pointer.slice(0, 12), branch })
        : t(`mergeScreen.choice.${c.choice}`, { branch });
    };
    const copyWords = { copyLabel: t("mergeScreen.copy"), copiedLabel: t("mergeScreen.copied"), failedLabel: t("mergeScreen.copyFailed") };
    return (
      <Stack sx={{ gap: 1.5 }} data-testid={testId}>
        <Typography variant="subtitle1" component="h3" data-testid={`${testId}-title`}>
          <span dir="ltr">{repo === "." ? path : `${repo}/${path}`}</span>
        </Typography>
        {file.resolved ? (
          <InlineAlert severity="success" title={t(`mergeScreen.kind.${file.kind}`)} testId={`${testId}-not-text`}>
            {t("mergeScreen.resolvedInWorktree")}
          </InlineAlert>
        ) : (
          <InlineAlert severity="warning" title={t(`mergeScreen.kind.${file.kind}`)} testId={`${testId}-not-text`}>
            <span dir="auto">{file.reason}</span>
          </InlineAlert>
        )}
        <CopyField label={t("mergeScreen.repoFolder")} value={file.worktree} maxRows={2} {...copyWords} testId={`${testId}-folder`} />
        {!file.resolved && file.commands.length > 0 && (
          <Stack sx={{ gap: 1 }} data-testid={`${testId}-commands`}>
            <Typography variant="body2">{t("mergeScreen.inTerminal")}</Typography>
            {file.commands.map((c) => (
              <CopyField key={c.choice} label={label(c)} value={c.command} maxRows={4} {...copyWords} testId={`${testId}-command-${c.choice}`} />
            ))}
          </Stack>
        )}
        <Box>
          <Button variant="outlined" disabled={refreshing} onClick={onRefresh} data-testid={`${testId}-refresh`}>
            {refreshing ? t("mergeScreen.refreshing") : t("mergeScreen.refresh")}
          </Button>
        </Box>
      </Stack>
    );
  }

  const saved = file.result ?? "";
  const text = draft ?? saved;
  const hunks = parseHunks(text);
  const setText = (next: string) => onDraft(next === saved ? undefined : next);
  /** The editor's text: what the user sees, a keystroke ahead of React's. */
  const doc = () => editor.current?.state.doc.toString() ?? text;

  /** Put the caret on a hunk and select it, so the next key acts on it. */
  const focusHunk = (hunk: Hunk | undefined) => {
    const view = editor.current;
    if (hunk === undefined || view === null) return;
    setCurrent(parseHunks(view.state.doc.toString()).findIndex((h) => h.start === hunk.start));
    view.dispatch({ selection: { anchor: hunk.start, head: hunk.end }, scrollIntoView: true });
    view.focus();
  };
  const caret = () => editor.current?.state.selection.main.from ?? 0;
  /** Take a hunk in the editor, one change (one undo step), then go to the hunk that comes next. */
  const take = (which: Take, hunk = hunkAt(parseHunks(doc()), caret())) => {
    const view = editor.current;
    if (hunk === undefined || view === null || !acts) return;
    view.dispatch({
      changes: { from: hunk.start, to: hunk.end, insert: hunkTaken(hunk, which) },
      userEvent: "input.take",
      annotations: isolateHistory.of("full"), // never joined with typing next to it: one Ctrl+Z, one take
    });
    const following = parseHunks(view.state.doc.toString()).find((h) => h.start >= hunk.start);
    if (following !== undefined) focusHunk(following);
    else view.focus(); // the last one taken: the editor keeps the keys (undo, save)
  };
  const save = async () => {
    setBusy(true);
    setRefused(null);
    try {
      const state = await saveMergeFile(slug, instanceId, repo, path, doc());
      onDraft(undefined);
      onSaved(state);
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  /** The screen's keys in the result, before CodeMirror's own (its Alt+↑/↓ would move a line). */
  const onKey = (event: globalThis.KeyboardEvent): boolean => {
    // By the key's place (event.code), not its letter: the same keys on a Hebrew layout.
    const alt = event.altKey && !event.ctrlKey && !event.metaKey;
    // The takes are Ctrl+Alt+1/2/3, not Alt+1/2/3: on Linux, Chrome and Firefox switch tabs with Alt+1…9. Never AltGr,
    // which types a character on many layouts.
    const ctrlAlt = event.ctrlKey && event.altKey && !event.metaKey && !event.shiftKey && !event.getModifierState("AltGraph");
    const now = () => parseHunks(doc());
    const keys: Record<string, () => void> = alt
      ? {
          ArrowDown: () => focusHunk(stepHunk(now(), caret(), 1)),
          ArrowUp: () => focusHunk(stepHunk(now(), caret(), -1)),
          PageDown: () => onStepFile(1),
          PageUp: () => onStepFile(-1),
        }
      : ctrlAlt
        ? { Digit1: () => take("ours"), Digit2: () => take("theirs"), Digit3: () => take("both") }
        : (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey
          ? { KeyS: () => void (acts && !busy && parseHunks(doc()).length === 0 && save()) }
          : {};
    const run = keys[event.code];
    if (run === undefined) return false;
    event.preventDefault();
    run();
    return true;
  };

  const side = (name: "base" | "ours" | "theirs") => (
    <Stack sx={{ minWidth: 0, gap: 0.5 }}>
      <Typography variant="body2" component="span" id={`${ids}-${name}`} sx={{ color: "text.secondary" }}>
        {name === "base" ? t("mergeScreen.base") : t(`mergeScreen.${name}`, { branch: file.labels[name] })}
      </Typography>
      <MergeCodeEditor
        value={file[name] ?? ""}
        base={name === "base" ? null : file.base}
        labelledBy={`${ids}-${name}`}
        describedBy={file[name] === null ? `${ids}-${name}-absent` : undefined}
        lines={ROWS}
        testId={`${testId}-${name}`}
      />
      {file[name] === null && (
        <Typography variant="caption" id={`${ids}-${name}-absent`} sx={{ color: "text.secondary" }}>
          {t(`mergeScreen.absent.${name}`)}
        </Typography>
      )}
    </Stack>
  );
  const at = current !== null && current < hunks.length ? current : hunks.length > 0 ? 0 : null;

  return (
    <Stack sx={{ gap: 1.5 }} data-testid={testId}>
      <Typography variant="subtitle1" component="h3" data-testid={`${testId}-title`}>
        <span dir="ltr">{repo === "." ? path : `${repo}/${path}`}</span>
      </Typography>
      <Box sx={{ display: "grid", gap: 1, gridTemplateColumns: { xs: "minmax(0, 1fr)", md: "repeat(3, minmax(0, 1fr))" } }}>
        {side("base")}
        {side("ours")}
        {side("theirs")}
      </Box>
      {file.base !== null && (
        <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${testId}-marks`}>
          {t("mergeScreen.marks")}
        </Typography>
      )}
      <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap", alignItems: "center" }} data-testid={`${testId}-hunks`}>
        <Typography variant="body2" aria-live="polite" data-testid={`${testId}-hunk-count`}>
          {hunks.length === 0
            ? t("mergeScreen.noHunks")
            : t("mergeScreen.hunkOf", { n: (at ?? 0) + 1, count: hunks.length, line: hunks[at ?? 0].line })}
        </Typography>
        <Button size="small" disabled={hunks.length === 0} onClick={() => focusHunk(stepHunk(hunks, caret(), -1))} data-testid={`${testId}-prev`}>
          {t("mergeScreen.prevHunk")}
        </Button>
        <Button size="small" disabled={hunks.length === 0} onClick={() => focusHunk(stepHunk(hunks, caret(), 1))} data-testid={`${testId}-next`}>
          {t("mergeScreen.nextHunk")}
        </Button>
        {(["ours", "theirs", "both"] as const).map((which) => (
          <Button
            key={which}
            size="small"
            variant="outlined"
            disabled={!acts || at === null}
            onClick={() => at !== null && take(which, hunks[at])}
            data-testid={`${testId}-take-${which}`}
          >
            {t(`mergeScreen.take.${which}`)}
          </Button>
        ))}
      </Stack>
      <Stack sx={{ gap: 0.5 }}>
        <Typography variant="body2" component="span" id={`${ids}-result`} sx={{ color: "text.secondary" }}>
          {t("mergeScreen.result")}
        </Typography>
        <MergeCodeEditor
          value={text}
          onChange={acts ? setText : undefined}
          base={file.base}
          labelledBy={`${ids}-result`}
          describedBy={`${ids}-keys`}
          onKey={onKey}
          viewRef={editor}
          lines={ROWS + 4}
          testId={`${testId}-result`}
        />
        <Typography variant="caption" id={`${ids}-keys`} sx={{ color: "text.secondary" }}>
          {t("mergeScreen.keys")}
        </Typography>
        {!merging && (
          <Typography variant="body2" data-testid={`${testId}-committed`}>
            {t("mergeScreen.committedReadOnly")}
          </Typography>
        )}
      </Stack>
      <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap", alignItems: "center" }}>
        <Button variant="contained" disabled={!acts || busy || hunks.length > 0} onClick={() => void save()} data-testid={`${testId}-save`}>
          {t("mergeScreen.saveFile")}
        </Button>
        <Button variant="outlined" disabled={!acts || busy || file.ours === null} onClick={() => setText(file.ours ?? "")} data-testid={`${testId}-all-ours`}>
          {t("mergeScreen.allOurs")}
        </Button>
        <Button variant="outlined" disabled={!acts || busy || file.theirs === null} onClick={() => setText(file.theirs ?? "")} data-testid={`${testId}-all-theirs`}>
          {t("mergeScreen.allTheirs")}
        </Button>
        {draft !== undefined && (
          <Button disabled={busy} onClick={() => onDraft(undefined)} data-testid={`${testId}-undo`}>
            {t("mergeScreen.undoEdits")}
          </Button>
        )}
        <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-state`}>
          {file.resolved && draft === undefined ? t("mergeScreen.fileSaved") : hunks.length > 0 ? t("mergeScreen.hunksLeft", { count: hunks.length }) : t("mergeScreen.fileReady")}
        </Typography>
      </Stack>
      {refused !== null && (
        <InlineAlert severity="error" title={t("mergeScreen.refused")} testId={`${testId}-refused`}>
          <span dir="auto">{refused}</span>
        </InlineAlert>
      )}
    </Stack>
  );
}
