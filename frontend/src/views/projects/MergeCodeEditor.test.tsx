import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { EditorView } from "@codemirror/view";
import { createRef } from "react";

import i18n from "../../i18n";
import { expectNoAxeViolations } from "../../test/axe";
import AppThemeWithLang from "../../theme/AppThemeWithLang";
import MergeCodeEditor from "./MergeCodeEditor";

type Props = Parameters<typeof MergeCodeEditor>[0];

function renderEditor(over: Partial<Props> = {}) {
  const viewRef = createRef<EditorView | null>() as { current: EditorView | null };
  const props: Props = { value: "one\ntwo\nthree\n", base: "one\nshared\nthree\n", labelledBy: "label", lines: 8, testId: "ed", viewRef, ...over };
  const ui = (p: Props) => (
    <AppThemeWithLang>
      <span id="label">Result</span>
      <span id="hint">Keys</span>
      <MergeCodeEditor {...p} />
    </AppThemeWithLang>
  );
  const utils = render(ui(props));
  return { ...utils, viewRef, rerender: (next: Partial<Props>) => utils.rerender(ui({ ...props, ...next })) };
}

/** Every style CodeMirror put in the page (a <style> element, or an adopted sheet where the browser has them). */
const styles = () =>
  [...document.querySelectorAll("style")].map((s) => s.textContent ?? "").join("\n") +
  [...(document.adoptedStyleSheets ?? [])].flatMap((sheet) => [...sheet.cssRules].map((r) => r.cssText)).join("\n");

const marks = () => [...screen.getByTestId("ed").querySelectorAll(".cm-line")].map((line) => line.getAttribute("data-mark") ?? "");

describe("MergeCodeEditor (JSW-34)", () => {
  it("is a named, described, left-to-right textbox with line numbers", async () => {
    renderEditor({ describedBy: "hint", onChange: () => {} });
    const box = screen.getByRole("textbox", { name: "Result" });
    expect(box).toHaveAccessibleDescription("Keys");
    expect(box).toHaveAttribute("aria-multiline", "true");
    expect(box).toHaveAttribute("dir", "ltr");
    expect(screen.getByTestId("ed")).toHaveAttribute("dir", "ltr");
    expect(screen.getByTestId("ed").querySelector(".cm-lineNumbers")).toHaveTextContent("1234");
    await expectNoAxeViolations(screen.getByTestId("ed"));
  });

  it("sends the user's edits through onChange, never a value put in from outside", () => {
    const onChange = vi.fn();
    const { viewRef, rerender } = renderEditor({ onChange });
    const view = viewRef.current as EditorView;
    view.dispatch({ changes: { from: 0, insert: "zero\n" }, userEvent: "input.type" });
    expect(onChange).toHaveBeenLastCalledWith("zero\none\ntwo\nthree\n");
    onChange.mockClear();
    rerender({ onChange, value: "replaced\n" });
    expect(view.state.doc.toString()).toBe("replaced\n");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("is read only without onChange", () => {
    const { viewRef } = renderEditor();
    const box = screen.getByRole("textbox", { name: "Result" });
    expect(box).toHaveAttribute("aria-readonly", "true");
    expect(viewRef.current?.state.readOnly).toBe(true);
  });

  it("marks the lines that differ from the base, follows edits, and drops the marks without a base", () => {
    const { viewRef, rerender } = renderEditor({ onChange: () => {} });
    expect(marks()).toEqual(["", "changed", "", ""]);
    const view = viewRef.current as EditorView;
    view.dispatch({ changes: { from: view.state.doc.length, insert: "four\n" } });
    expect(marks()).toEqual(["", "changed", "", "added", ""]);
    rerender({ onChange: () => {}, base: null });
    expect(marks()).toEqual(["", "", "", "", ""]);
    rerender({ onChange: () => {}, base: "one\ntwo\nthree\nfour\n" });
    expect(marks()).toEqual(["", "", "", "", ""]);
  });

  it("gives the screen's keys first: one it handles never reaches CodeMirror's own", async () => {
    const user = userEvent.setup();
    const onKey = vi.fn((event: KeyboardEvent) => event.code === "ArrowDown" && event.altKey);
    const { viewRef } = renderEditor({ onChange: () => {}, onKey });
    const view = viewRef.current as EditorView;
    view.focus();
    view.dispatch({ selection: { anchor: 0 } });
    await user.keyboard("{Alt>}{ArrowDown}{/Alt}"); // CodeMirror's own would move the line down
    expect(onKey).toHaveBeenCalled();
    expect(view.state.doc.toString()).toBe("one\ntwo\nthree\n");
    onKey.mockImplementation(() => false);
    await user.keyboard("{Alt>}{ArrowDown}{/Alt}"); // not the screen's: CodeMirror moves the line
    expect(view.state.doc.toString()).toBe("two\none\nthree\n");
    await user.keyboard("{Control>}z{/Control}");
    expect(view.state.doc.toString()).toBe("one\ntwo\nthree\n");
    await user.keyboard("{Control>}{Shift>}z{/Shift}{/Control}");
    expect(view.state.doc.toString()).toBe("two\none\nthree\n");
  });

  it("is styled from the palette's CSS variables, so light, dark and every theme follow", () => {
    renderEditor();
    const css = styles();
    for (const name of ["--mui-palette-background-paper", "--mui-palette-background-sunken", "--mui-palette-text-primary", "--mui-palette-controlBorder", "--mui-palette-success-mainChannel", "--mui-palette-focusRing"]) {
      expect(css).toContain(`var(${name}`); // the focus ring's with a fallback after a comma
    }
  });

  it("says CodeMirror's words in the page's language: its search panel in Hebrew", async () => {
    await i18n.changeLanguage("he");
    const user = userEvent.setup();
    const { viewRef } = renderEditor({ onChange: () => {} });
    viewRef.current?.focus();
    await user.keyboard("{Control>}f{/Control}");
    expect(await screen.findByRole("textbox", { name: "חיפוש" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "הבא" })).toBeInTheDocument();
    expect(screen.getByTestId("ed")).toHaveAttribute("dir", "ltr");
  });
});
