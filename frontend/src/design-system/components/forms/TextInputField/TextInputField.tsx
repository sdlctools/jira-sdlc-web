import type { ReactNode } from "react";
import TextField from "@mui/material/TextField";
import { useTheme } from "@mui/material/styles";

import type { VisibleLabel } from "../../a11y";

export type TextInputFieldProps = {
  label: VisibleLabel;
  value: string;
  onChange: (value: string) => void;
  /** A caption under it — what goes in it; it describes the input. */
  helperText?: ReactNode;
  /** The value is not one it takes: the field is marked invalid, and `helperText` should say why. */
  error?: boolean;
  /** Shown while it is empty — an example, never the label's words. */
  placeholder?: string;
  /** `ltr` for machine words (an id, a CSS value), `auto` for a reader's own: theirs once there are some, the page's while
   * it is empty (the browser would lay a Hebrew placeholder out left to right). Absent, the page's. */
  dir?: "ltr" | "auto";
  disabled?: boolean;
  /** The input's `id` — for a host that moves focus to it. Absent, MUI's own. */
  id?: string;
  /**
   * Several lines — a summary, a description: the box grows with
   * the words, from two lines to six. Absent, one line.
   */
  multiline?: boolean;
  /** With `multiline`: the box starts at this many lines and grows to twice that (a file to edit). Absent, two to six. */
  rows?: number;
  /** Set in the theme's monospace face, never spell-checked (a file, code). */
  monospace?: boolean;
  /**
   * What the input takes: `number` (a spin box), `date` (the
   * browser's date picker, `YYYY-MM-DD`) or `datetime-local` (a date and a
   * time of day, `YYYY-MM-DDTHH:mm`, the reader's own zone). The value is
   * still a string, `""` for none. Absent, words.
   */
  type?: "text" | "number" | "date" | "datetime-local";
  /** On the input. */
  testId: string;
};

/**
 * **A labelled text input** — one line of words, its label always
 * shrunk above it (as `SelectField`'s), a caption that describes it and an
 * invalid state. The theme editor's ids, names, font stacks and sizes; the
 * MDX editor's metadata, several lines of it, a number or a date.
 */
function TextInputField({ label, value, onChange, helperText, error = false, placeholder, dir, disabled = false, id, multiline = false, rows, monospace = false, type = "text", testId }: TextInputFieldProps) {
  const theme = useTheme();
  const lines = multiline ? (rows !== undefined && rows > 0 ? { minRows: rows, maxRows: rows * 2 } : { minRows: 2, maxRows: 6 }) : null;
  return (
    <TextField
      label={label}
      value={value}
      onChange={(event) => onChange(event.target.value)}
      helperText={helperText}
      error={error}
      placeholder={placeholder}
      disabled={disabled}
      id={id}
      type={type}
      size="small"
      fullWidth
      {...(lines !== null ? { multiline: true, ...lines } : {})}
      {...(monospace ? { sx: { "& textarea, & input": { fontFamily: theme.typography.fontFamilyMonospace, fontSize: "0.8125rem" } } } : {})}
      slotProps={{
        inputLabel: { shrink: true },
        htmlInput: { "data-testid": testId, dir: dir === "auto" && value === "" ? undefined : dir, spellCheck: multiline && !monospace, autoComplete: "off" },
      }}
    />
  );
}

export default TextInputField;
