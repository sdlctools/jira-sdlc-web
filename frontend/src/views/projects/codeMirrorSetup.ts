/**
 * **The merge screen's CodeMirror 6 set-up** (JSW-34): what the editors on the three-way merge screen share, apart
 * from React. CodeMirror is a dependency of this screen only (approved 2026-11-28; `docs/design/README.md` →
 * "Dependencies outside the design system"), so everything that imports it sits beside the screen and reaches the
 * browser in the screen's own lazy chunk, never the main one.
 *
 * - `changeMarks(base)`: the lines that differ from git's base (stage 1), marked in a gutter and on the line, kept
 *   current as the text is edited (`Chunk.updateB`).
 * - `paletteTheme(theme)`: the editor's colours as the palette's CSS variables, so light, dark and every theme follow
 *   without a second theme; CodeMirror's own style sheets, not emotion's, so the RTL plugin never flips them.
 * - `phrasesOf(t)`: the words CodeMirror shows (its search panel), from the catalogs.
 */
import { EditorState, RangeSetBuilder, StateField, Text, type Extension } from "@codemirror/state";
import { Decoration, EditorView, GutterMarker, gutter, type DecorationSet } from "@codemirror/view";
import { Chunk } from "@codemirror/merge";
import { alpha as alphaOf, type Theme } from "@mui/material/styles";
import type { TFunction } from "i18next";

import { monospaceOf } from "../../design-system/theme/typography";

/** A line's mark against the base: added (the base has nothing there), changed, or lines removed just above it. */
export type LineMark = "added" | "changed" | "removed";

class MarkGutter extends GutterMarker {
  readonly mark: LineMark;
  constructor(mark: LineMark) {
    super();
    this.mark = mark;
    this.elementClass = `cm-jsw-mark-${mark}`;
  }
  eq(other: MarkGutter) {
    return other.mark === this.mark;
  }
}
const GUTTERS: Record<LineMark, MarkGutter> = { added: new MarkGutter("added"), changed: new MarkGutter("changed"), removed: new MarkGutter("removed") };
const LINES: Record<LineMark, Decoration> = {
  added: Decoration.line({ class: "cm-jsw-added", attributes: { "data-mark": "added" } }),
  changed: Decoration.line({ class: "cm-jsw-changed", attributes: { "data-mark": "changed" } }),
  removed: Decoration.line({ class: "cm-jsw-removed", attributes: { "data-mark": "removed" } }),
};

type Marks = { chunks: readonly Chunk[]; lines: DecorationSet; gutter: ReturnType<RangeSetBuilder<MarkGutter>["finish"]> };

/** Each line's mark, from the chunks of a diff of the base against the document. */
export function lineMarks(chunks: readonly Chunk[], doc: Text): Map<number, LineMark> {
  const marks = new Map<number, LineMark>();
  for (const chunk of chunks) {
    if (chunk.fromB < chunk.toB) {
      const mark: LineMark = chunk.fromA === chunk.toA ? "added" : "changed";
      const last = doc.lineAt(chunk.endB).number;
      for (let n = doc.lineAt(chunk.fromB).number; n <= last; n += 1) marks.set(n, mark);
    } else if (chunk.fromA < chunk.toA) {
      // Removed lines only: the line that now follows them carries the mark (the last line when they ended the file).
      const n = doc.lineAt(Math.min(chunk.fromB, doc.length)).number;
      if (!marks.has(n)) marks.set(n, "removed");
    }
  }
  return marks;
}

function marksOf(chunks: readonly Chunk[], doc: Text): Marks {
  const lines = new RangeSetBuilder<Decoration>();
  const gutters = new RangeSetBuilder<MarkGutter>();
  const marks = lineMarks(chunks, doc);
  for (const n of [...marks.keys()].sort((a, b) => a - b)) {
    const line = doc.line(n);
    const mark = marks.get(n) as LineMark;
    lines.add(line.from, line.from, LINES[mark]);
    gutters.add(line.from, line.from, GUTTERS[mark]);
  }
  return { chunks, lines: lines.finish(), gutter: gutters.finish() };
}

/** The lines that differ from `base`, marked; nothing when there is no base (both sides added the file). */
export function changeMarks(base: string | null): Extension {
  if (base === null) return [];
  const a = Text.of(base.split(/\r?\n/));
  const field = StateField.define<Marks>({
    create: (state) => marksOf(Chunk.build(a, state.doc), state.doc),
    update: (value, tr) => (tr.docChanged ? marksOf(Chunk.updateB(value.chunks, a, tr.state.doc, tr.changes), tr.state.doc) : value),
    provide: (f) => EditorView.decorations.from(f, (m) => m.lines),
  });
  return [
    field,
    gutter({ class: "cm-jsw-marks", markers: (view) => view.state.field(field).gutter, initialSpacer: () => GUTTERS.changed }),
  ];
}

/** The words CodeMirror shows, translated: its search panel and its few announcements. */
export function phrasesOf(t: TFunction): Extension {
  const keys = {
    Find: "find", Replace: "replace", next: "next", previous: "previous", all: "all", "match case": "matchCase",
    regexp: "regexp", "by word": "byWord", replace: "replaceOne", "replace all": "replaceAll", close: "close",
    "current match": "currentMatch", "on line": "onLine", "replaced $ matches": "replacedMatches",
    "replaced match on line $": "replacedMatchOnLine", "Go to line": "goToLine", go: "go",
    "Control character": "controlCharacter", "Selection deleted": "selectionDeleted",
  } as const;
  return EditorState.phrases.of(Object.fromEntries(Object.entries(keys).map(([phrase, key]) => [phrase, t(`mergeScreen.editor.${key}`)])));
}

type Hue = "primary" | "success" | "warning" | "error" | "info";

/** `rgb(<a palette colour's channels> / alpha)`: a tint of a palette colour that follows its scheme. */
const tint = (theme: Theme, hue: Hue, alpha: number): string =>
  theme.vars !== undefined ? `rgb(${theme.vars.palette[hue].mainChannel} / ${alpha})` : alphaOf(theme.palette[hue].main, alpha);

/** The editor's look from the theme: the palette's CSS variables (the app's theme has them), else its plain values. */
export function paletteTheme(theme: Theme, lines: number): Extension {
  const p = (theme.vars?.palette ?? theme.palette) as Theme["palette"];
  // The theme's focus ring, its numbers in pixels (CodeMirror's style sheets add no unit).
  const ring = Object.fromEntries(Object.entries(theme.mixins.focusRing ?? {}).map(([k, v]) => [k, typeof v === "number" ? `${v}px` : v]));
  const radius = typeof theme.shape.borderRadius === "number" ? `${theme.shape.borderRadius}px` : theme.shape.borderRadius;
  return EditorView.theme({
    "&": {
      color: p.text.primary,
      backgroundColor: p.background.paper,
      border: `1px solid ${p.controlBorder}`,
      borderRadius: radius,
      fontSize: "0.875rem",
      height: `calc(${lines} * 1.5em + 10px)`,
    },
    "&.cm-focused": ring,
    ".cm-scroller": { fontFamily: monospaceOf(theme), lineHeight: "1.5", overflow: "auto", borderRadius: radius },
    ".cm-content": { caretColor: p.text.primary },
    ".cm-cursor, .cm-dropCursor": { borderLeftColor: p.text.primary },
    "&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground, .cm-selectionLayer .cm-selectionBackground, .cm-content ::selection": {
      backgroundColor: tint(theme, "primary", 0.28),
    },
    ".cm-activeLine": { backgroundColor: tint(theme, "primary", 0.06) },
    ".cm-gutters": { backgroundColor: p.background.sunken, color: p.text.secondary, borderRight: `1px solid ${p.divider}` },
    ".cm-activeLineGutter": { backgroundColor: tint(theme, "primary", 0.12), color: p.text.primary },
    ".cm-jsw-marks": { width: "4px" },
    ".cm-jsw-marks .cm-gutterElement": { padding: "0" },
    ".cm-jsw-mark-added": { backgroundColor: p.success.main },
    ".cm-jsw-mark-changed": { backgroundColor: p.warning.main },
    ".cm-jsw-mark-removed": { borderTop: `3px solid ${p.error.main}` },
    ".cm-jsw-added": { backgroundColor: tint(theme, "success", 0.12) },
    ".cm-jsw-changed": { backgroundColor: tint(theme, "warning", 0.12) },
    ".cm-jsw-removed": { boxShadow: `inset 0 2px 0 ${p.error.main}` },
    ".cm-searchMatch": { backgroundColor: tint(theme, "info", 0.25), outline: `1px solid ${p.info.main}` },
    ".cm-searchMatch.cm-searchMatch-selected": { backgroundColor: tint(theme, "info", 0.45) },
    ".cm-panels": { backgroundColor: p.background.sunken, color: p.text.primary },
    // CodeMirror's panel words are 70-80 % of the editor's size: too small to read; the body's small size instead.
    ".cm-panel.cm-search": { fontSize: "0.8125rem", padding: "6px 8px" },
    ".cm-panel.cm-search .cm-textfield, .cm-panel.cm-search .cm-button, .cm-panel.cm-search label": { fontSize: "inherit" },
    ".cm-panel.cm-search .cm-textfield": { padding: "2px 6px" },
    ".cm-panels.cm-panels-top": { borderBottom: `1px solid ${p.divider}` },
    ".cm-panel input, .cm-panel button, .cm-textfield, .cm-button": {
      color: p.text.primary,
      backgroundColor: p.background.paper,
      backgroundImage: "none",
      border: `1px solid ${p.controlBorder}`,
      borderRadius: "4px",
      fontFamily: theme.typography.fontFamily ?? "inherit",
    },
    ".cm-panel button:focus-visible, .cm-panel input:focus-visible": { ...ring },
    ".cm-panel label": { fontFamily: theme.typography.fontFamily ?? "inherit" },
  });
}
