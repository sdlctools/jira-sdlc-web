import { useRef, useState, type KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { refusalText } from "../../api/client";
import type { MergeFile, MergeScreen } from "../../api/types";
import { getMergeFile, saveMergeFile } from "../../api/workspace";
import { InlineAlert } from "../../design-system/components/feedback";
import { TextInputField } from "../../design-system/components/forms";
import { LoadingLine } from "../../design-system/components/states";
import { useLoad } from "../shared/useLoad";
import { hunkAt, parseHunks, stepHunk, takeHunk, type Hunk, type Take } from "./mergeHunks";

type Props = {
  slug: string;
  instanceId: number;
  repo: string;
  path: string;
  /** Staff on the app that may act on this worktree. */
  acts: boolean;
  /** The user's unsaved result, when there is one (kept by the screen across files). */
  draft: string | undefined;
  onDraft: (text: string | undefined) => void;
  /** The file was written and staged: the screen's new state. */
  onSaved: (state: MergeScreen) => void;
  /** Move to the next (`1`) or the previous (`-1`) file. */
  onStepFile: (step: 1 | -1) => void;
  /** Bumped when the file changed on the server (a save): it is read again. */
  version: number;
  testId: string;
};

const ROWS = 12;

/**
 * **One conflicted file on the merge screen** (JSW-34): git's three stages, read only (base, ours, theirs), and the
 * result to edit, which starts as the worktree's file with git's markers. Each hunk can be taken from ours, theirs or
 * both, by its buttons or the keyboard (in the result: Alt+↓/↑ the next or previous hunk, Alt+1/2/3 take ours, theirs,
 * both; Alt+PageDown/PageUp the next or previous file; Ctrl+S saves the file). Saving writes the result to the worktree
 * and stages it; the server refuses one that still has a marker. A file the screen can't show (binary, a member
 * pointer, a symlink, deleted on one side, too large) says why and points to the worktree.
 *
 * The editor is the design system's text field (`TextInputField`, monospace, left to right): the code stays left to
 * right on a Hebrew page.
 */
export default function MergeFilePanel({ slug, instanceId, repo, path, acts, draft, onDraft, onSaved, onStepFile, version, testId }: Props) {
  const { t } = useTranslation();
  const loaded = useLoad<MergeFile>(() => getMergeFile(slug, instanceId, repo, path), `${repo}:${path}:${version}`);
  const file = loaded.data;
  const box = useRef<HTMLInputElement | HTMLTextAreaElement | null>(null);
  const [current, setCurrent] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);

  if (file === undefined && loaded.loading) return <LoadingLine testId={`${testId}-loading`}>{t("mergeScreen.fileLoading")}</LoadingLine>;
  if (file === undefined) {
    return (
      <InlineAlert severity="error" title={t("mergeScreen.fileError")} testId={`${testId}-error`}>
        <span dir="auto">{refusalText(loaded.error)}</span>
      </InlineAlert>
    );
  }
  if (file.kind !== "text") {
    return (
      <InlineAlert severity="warning" title={t(`mergeScreen.kind.${file.kind}`)} testId={`${testId}-not-text`}>
        <span dir="auto">{file.reason}</span>
      </InlineAlert>
    );
  }

  const saved = file.result ?? "";
  const text = draft ?? saved;
  const hunks = parseHunks(text);
  const setText = (next: string) => onDraft(next === saved ? undefined : next);

  /** Put the caret on a hunk and select it, so the next key acts on it. */
  const focusHunk = (hunk: Hunk | undefined, within = text) => {
    if (hunk === undefined) return;
    setCurrent(parseHunks(within).findIndex((h) => h.start === hunk.start));
    const el = box.current;
    if (el !== null) {
      el.focus();
      el.setSelectionRange(hunk.start, hunk.end);
    }
  };
  const caret = () => box.current?.selectionStart ?? 0;
  const take = (which: Take, hunk = hunkAt(hunks, caret())) => {
    if (hunk === undefined) return;
    const next = takeHunk(text, hunk, which);
    setText(next);
    // The caret on the hunk that comes next, once React has the new text in the box.
    const following = parseHunks(next).find((h) => h.start >= hunk.start);
    requestAnimationFrame(() => focusHunk(following, next));
  };
  const save = async () => {
    setBusy(true);
    setRefused(null);
    try {
      const state = await saveMergeFile(slug, instanceId, repo, path, text);
      onDraft(undefined);
      onSaved(state);
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    // By the key's place (event.code), not its letter: the same keys on a Hebrew layout.
    const alt = event.altKey && !event.ctrlKey && !event.metaKey;
    const keys: Record<string, () => void> = alt
      ? {
          ArrowDown: () => focusHunk(stepHunk(hunks, caret(), 1)),
          ArrowUp: () => focusHunk(stepHunk(hunks, caret(), -1)),
          Digit1: () => take("ours"),
          Digit2: () => take("theirs"),
          Digit3: () => take("both"),
          PageDown: () => onStepFile(1),
          PageUp: () => onStepFile(-1),
        }
      : (event.ctrlKey || event.metaKey) && !event.altKey
        ? { KeyS: () => void (acts && !busy && save()) }
        : {};
    const run = keys[event.code];
    if (run !== undefined) {
      event.preventDefault();
      run();
    }
  };

  const side = (name: "base" | "ours" | "theirs") => (
    <Box sx={{ minWidth: 0 }}>
      <TextInputField
        label={name === "base" ? t("mergeScreen.base") : t(`mergeScreen.${name}`, { branch: file.labels[name] })}
        value={file[name] ?? ""}
        onChange={() => {}}
        helperText={file[name] === null ? t(`mergeScreen.absent.${name}`) : undefined}
        multiline
        rows={ROWS}
        monospace
        dir="ltr"
        readOnly
        testId={`${testId}-${name}`}
      />
    </Box>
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
            disabled={at === null}
            onClick={() => at !== null && take(which, hunks[at])}
            data-testid={`${testId}-take-${which}`}
          >
            {t(`mergeScreen.take.${which}`)}
          </Button>
        ))}
      </Stack>
      <TextInputField
        label={t("mergeScreen.result")}
        value={text}
        onChange={setText}
        helperText={t("mergeScreen.keys")}
        multiline
        rows={ROWS + 4}
        monospace
        dir="ltr"
        disabled={!acts}
        inputRef={box}
        onKeyDown={onKeyDown}
        testId={`${testId}-result`}
      />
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
