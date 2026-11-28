import { useEffect, useRef, type RefObject } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import { useTheme } from "@mui/material/styles";
import { Annotation, Compartment, EditorState, Prec } from "@codemirror/state";
import {
  EditorView,
  drawSelection,
  highlightActiveLine,
  highlightActiveLineGutter,
  highlightSpecialChars,
  keymap,
  lineNumbers,
} from "@codemirror/view";
import { defaultKeymap, history, historyKeymap, redo } from "@codemirror/commands";
import { highlightSelectionMatches, search, searchKeymap } from "@codemirror/search";

import { changeMarks, paletteTheme, phrasesOf } from "./codeMirrorSetup";

type Props = {
  /** The text. Edited in the editor, it comes back through `onChange`; set from outside, it replaces the editor's. */
  value: string;
  /** The user's edits; without it the editor is read only (it can still be focused, selected, searched and copied). */
  onChange?: (text: string) => void;
  /** Git's base for this file: the lines that differ from it are marked. `null`: no marks. */
  base: string | null;
  /** The id of the element that names the editor (its visible label), and of the one that describes it. */
  labelledBy: string;
  describedBy?: string;
  /** Keys the screen handles before CodeMirror's own (a hunk's take, the next file): true when it handled one. */
  onKey?: (event: KeyboardEvent, view: EditorView) => boolean;
  /** The editor, for the screen's actions on its text and selection. */
  viewRef?: RefObject<EditorView | null>;
  /** Its height, in lines. */
  lines: number;
  testId: string;
};

/** Set on the transaction that puts `value` in from outside, so it isn't sent back as the user's edit. */
const External = Annotation.define<boolean>();

/**
 * **A CodeMirror 6 editor on the merge screen** (JSW-34): line numbers, undo and redo, search (Ctrl+F), CodeMirror's
 * keymaps, and the lines that differ from git's base marked. Code is left to right whatever the page's direction: the
 * box carries `dir="ltr"` and CodeMirror's own style sheets aren't flipped by the RTL plugin. Its colours are the
 * palette's CSS variables (`codeMirrorSetup.ts`). The editor is made once per mount; `value` and `base` set later
 * are put into it.
 */
export default function MergeCodeEditor({ value, onChange, base, labelledBy, describedBy, onKey, viewRef, lines, testId }: Props) {
  const { t } = useTranslation();
  const theme = useTheme();
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  // The latest callbacks, read by the editor's handlers (made once).
  const latest = useRef({ onChange, onKey });
  latest.current = { onChange, onKey };
  const marks = useRef(new Compartment());
  const look = useRef(new Compartment());
  const readOnly = onChange === undefined;

  useEffect(() => {
    const parent = host.current;
    if (parent === null) return;
    const editor = new EditorView({
      parent,
      state: EditorState.create({
        doc: value,
        extensions: [
          Prec.highest(EditorView.domEventHandlers({ keydown: (event, v) => latest.current.onKey?.(event, v) ?? false })),
          lineNumbers(),
          highlightActiveLineGutter(),
          highlightSpecialChars(),
          history(),
          drawSelection(),
          highlightActiveLine(),
          highlightSelectionMatches(),
          search({ top: true }),
          // Ctrl+Shift+Z redoes on every platform (CodeMirror binds it on Linux and macOS only), as the screen's hint says.
          keymap.of([{ key: "Mod-Shift-z", run: redo, preventDefault: true }, ...searchKeymap, ...historyKeymap, ...defaultKeymap]),
          EditorState.readOnly.of(readOnly),
          EditorView.contentAttributes.of({
            "aria-labelledby": labelledBy,
            ...(describedBy !== undefined && { "aria-describedby": describedBy }),
            dir: "ltr",
            "data-testid": `${testId}-content`,
          }),
          EditorView.editorAttributes.of({ dir: "ltr" }),
          phrasesOf(t),
          marks.current.of(changeMarks(base)),
          look.current.of(paletteTheme(theme, lines)),
          EditorView.updateListener.of((update) => {
            if (update.docChanged && !update.transactions.some((tr) => tr.annotation(External))) {
              latest.current.onChange?.(update.state.doc.toString());
            }
          }),
        ],
      }),
    });
    view.current = editor;
    if (viewRef !== undefined) viewRef.current = editor;
    return () => {
      editor.destroy();
      view.current = null;
      if (viewRef !== undefined) viewRef.current = null;
    };
    // Made once per mount: the rest is put in by the effects below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const editor = view.current;
    if (editor === null || editor.state.doc.toString() === value) return;
    editor.dispatch({ changes: { from: 0, to: editor.state.doc.length, insert: value }, annotations: External.of(true) });
  }, [value]);

  useEffect(() => {
    view.current?.dispatch({ effects: marks.current.reconfigure(changeMarks(base)) });
  }, [base]);

  useEffect(() => {
    view.current?.dispatch({ effects: look.current.reconfigure(paletteTheme(theme, lines)) });
  }, [theme, lines]);

  return <Box ref={host} dir="ltr" sx={{ minWidth: 0 }} data-testid={testId} />;
}
