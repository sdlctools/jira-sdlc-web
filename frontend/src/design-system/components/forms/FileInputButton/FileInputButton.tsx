import type { ReactNode } from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";
import UploadFileRoundedIcon from "@mui/icons-material/UploadFileRounded";

import { visuallyHidden, type VisibleLabel } from "../../a11y";

export type FileInputButtonProps = {
  label: VisibleLabel;
  /** The file types offered — `".csv"`, or a list (`[".csv", ".zip"]`). */
  accept: string | readonly string[];
  /** The files picked — never called with none. */
  onFiles: (files: File[]) => void;
  multiple?: boolean;
  variant?: "contained" | "outlined";
  size?: "small" | "medium";
  /** The icon at the start; `null` for none. */
  startIcon?: ReactNode;
  disabled?: boolean;
  /** Its icon alone, for a narrow place: the label is its tooltip and its accessible name. */
  iconOnly?: boolean;
  /** On the button; the hidden input is `<testId>-input`. */
  testId: string;
  /**
   * The hidden input's own test id, for a screen whose tests named it before
   * it moved onto this button (`settings-import-input`). Absent, `<testId>-input`.
   */
  inputTestId?: string;
};

/**
 * **A button that picks a file**: a `label` button over a hidden
 * `<input type="file">` — the one technique.
 * The input is emptied after each pick, so choosing the same file again
 * still reads it.
 */
function FileInputButton({
  label,
  accept,
  onFiles,
  multiple = false,
  variant = "contained",
  size = "medium",
  startIcon,
  disabled = false,
  iconOnly = false,
  testId,
  inputTestId = `${testId}-input`,
}: FileInputButtonProps) {
  const icon = startIcon === undefined ? <UploadFileRoundedIcon /> : startIcon;
  const input = (
    <input
      hidden
      type="file"
      accept={typeof accept === "string" ? accept : accept.join(",")}
      multiple={multiple}
      disabled={disabled}
      data-testid={inputTestId}
      onChange={(event) => {
        const files = [...(event.target.files ?? [])];
        event.target.value = "";
        if (files.length > 0) onFiles(files);
      }}
    />
  );
  if (iconOnly) {
    return (
      <Tooltip title={label}>
        <Box component="span" sx={{ display: "inline-flex", flexShrink: 0 }}>
          <IconButton component="label" size="small" color="primary" disabled={disabled} data-testid={testId}>
            {icon}
            <Box component="span" sx={visuallyHidden}>{label}</Box>
            {input}
          </IconButton>
        </Box>
      </Tooltip>
    );
  }
  return (
    <Button component="label" variant={variant} size={size} disabled={disabled} startIcon={icon} data-testid={testId}>
      {label}
      {input}
    </Button>
  );
}

export default FileInputButton;
