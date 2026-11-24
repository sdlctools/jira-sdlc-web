import { useEffect, useRef, useState, type ReactNode } from "react";
import Box from "@mui/material/Box";
import Grow from "@mui/material/Grow";
import Paper from "@mui/material/Paper";
import CloseRoundedIcon from "@mui/icons-material/CloseRounded";

import { IconAction } from "../../toolbars";

/** How long a toast stays when it does not say: 30 s. */
export const TOAST_DURATION_MS = 30_000;

export type ToastSeverity = "info" | "success" | "warning" | "error";

export type ToastItem = {
  /** Stable while the toast is shown: its timer and its test id follow it. */
  key: string;
  /** The toast's body: a line of text or a block with its own buttons. */
  content: ReactNode;
  /** The colour of its edge; absent, `info`. */
  severity?: ToastSeverity;
  /** In ms; absent, `TOAST_DURATION_MS`; `null` until dismissed. */
  duration?: number | null;
};

export type ToastStackProps = {
  /** Oldest first: the newest sits nearest the corner. */
  items: readonly ToastItem[];
  /** Its close button or its timer: the caller drops it from `items`. */
  onDismiss: (key: string) => void;
  /** At most this many are drawn (the newest); the caller keeps the rest elsewhere. Default 4. */
  max?: number;
  /** The close button's name. */
  closeLabel: string;
  /** The region's name, read by a screen reader ("Notifications"). */
  label: string;
  testId: string;
};

type ToastProps = { item: ToastItem; onDismiss: (key: string) => void; closeLabel: string; testId: string };

/** One toast: its timer pauses while the pointer or the focus is on it, and goes on with what was left. */
function Toast({ item, onDismiss, closeLabel, testId }: ToastProps) {
  const duration = item.duration === undefined ? TOAST_DURATION_MS : item.duration;
  const [paused, setPaused] = useState(false);
  const remaining = useRef(duration);
  const dismiss = useRef(onDismiss);
  useEffect(() => { dismiss.current = onDismiss; }, [onDismiss]);

  useEffect(() => {
    if (paused || remaining.current === null) return;
    const started = Date.now();
    const timer = setTimeout(() => dismiss.current(item.key), remaining.current);
    return () => {
      clearTimeout(timer);
      if (remaining.current !== null) remaining.current = Math.max(0, remaining.current - (Date.now() - started));
    };
  }, [paused, item.key]);

  return (
    <Grow in appear>
      <Paper
        elevation={6}
        data-testid={testId}
        onMouseEnter={() => setPaused(true)}
        onMouseLeave={() => setPaused(false)}
        onFocus={() => setPaused(true)}
        onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setPaused(false); }}
        sx={{
          pointerEvents: "auto",
          display: "flex",
          alignItems: "flex-start",
          gap: 1,
          py: 1.25,
          paddingInlineStart: 1.75,
          paddingInlineEnd: 0.5,
          borderInlineStart: "4px solid",
          borderColor: `${item.severity ?? "info"}.main`,
        }}
      >
        <Box sx={{ flex: 1, minWidth: 0 }}>{item.content}</Box>
        <IconAction label={closeLabel} onClick={() => onDismiss(item.key)} testId={`${testId}-close`}>
          <CloseRoundedIcon fontSize="small" />
        </IconAction>
      </Paper>
    </Grow>
  );
}

/**
 * **Toasts that pile up** in the window's bottom-end corner: each a
 * paper with its own content, a close button and a timer (30 s by
 * default) that pauses under the pointer or the focus. Several stay at
 * once, the newest nearest the corner; past `max` the oldest are not
 * drawn. Unlike `useSnackbar()` (one message at a time, in order) the
 * caller owns the list: what a toast shows is usually reachable
 * elsewhere too, so it can go by itself. The region is `aria-live`
 * polite: a new toast is read when the reader is idle.
 */
function ToastStack({ items, onDismiss, max = 4, closeLabel, label, testId }: ToastStackProps) {
  const shown = items.slice(-max);
  return (
    <Box
      role="region"
      aria-label={label}
      aria-live="polite"
      data-testid={testId}
      sx={{
        position: "fixed",
        bottom: 16,
        insetInlineEnd: 16,
        zIndex: (theme) => theme.zIndex.snackbar,
        width: "min(420px, calc(100vw - 32px))",
        display: "flex",
        flexDirection: "column",
        gap: 1,
        // The empty corner lets clicks through; each toast takes its own back.
        pointerEvents: "none",
      }}
    >
      {shown.map((item) => (
        <Toast key={item.key} item={item} onDismiss={onDismiss} closeLabel={closeLabel} testId={`${testId}-${item.key}`} />
      ))}
    </Box>
  );
}

export default ToastStack;
