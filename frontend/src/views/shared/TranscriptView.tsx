import { useMemo, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";

import type { TranscriptEntry } from "../../api/types";
import { joinResults, type Row } from "./transcriptRows";
import { MarkdownText } from "../../design-system/patterns/content";


/** Past this, a human message (a skill's whole body, pasted output) is folded to its start. */
const LONG_USER = 1200;

type Props = {
  entries: TranscriptEntry[];
  /** The run is still going: a call with no result yet reads "running…". */
  live?: boolean;
  /** The list's accessible name. */
  label: string;
  /** What shows with no entries. */
  emptyText: string;
  /** Something to draw under a tool call, by its id: a setup run's question or permission, as it was decided. */
  afterTool?: (id: string) => ReactNode;
  /** Show only its last this many steps, with "Show earlier steps (N)" above them; absent, every step. */
  tail?: number;
  testId: string;
};

/**
 * **A transcript, read** (onboarding slice 4c): a setup run's or a synced conversation's entries
 * (`core/transcript.py`) as one list — the human's messages, the assistant's text as Markdown, its
 * thinking folded, each tool call on one line with its input and output folded under it (joined
 * by id, since a result can arrive in a later read), notes, and the end. A subagent's entries are
 * indented. Machine text (commands, paths, output) reads left to right; prose follows its letters.
 */
export default function TranscriptView({ entries, live = false, label, emptyText, afterTool, tail, testId }: Props) {
  const { t } = useTranslation();
  const rows = useMemo(() => joinResults(entries), [entries]);
  const [all, setAll] = useState(false);
  if (rows.length === 0) {
    return <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-empty`}>{emptyText}</Typography>;
  }
  // The earlier steps folded away: the page keeps one scroll, the latest steps in view.
  const hidden = tail === undefined || all ? 0 : Math.max(0, rows.length - tail);
  return (
    <Box sx={{ minWidth: 0, bgcolor: "background.sunken", borderRadius: 1 }}>
      {hidden > 0 && (
        <Button size="small" onClick={() => setAll(true)} sx={{ mx: 1, mt: 1 }} data-testid={`${testId}-earlier`}>
          {t("transcript.earlier", { count: hidden })}
        </Button>
      )}
      <Box
        component="ol"
        aria-label={label}
        aria-live={live ? "polite" : undefined}
        data-testid={testId}
        sx={{ listStyle: "none", m: 0, p: 1.5, display: "flex", flexDirection: "column", gap: 1.25 }}
      >
        {rows.map((row, i) => i < hidden ? null : (
          <Box
            component="li"
            key={i}
            data-kind={row.entry.kind}
            data-sidechain={row.entry.sidechain ? "true" : undefined}
            sx={row.entry.sidechain ? { paddingInlineStart: 2, borderInlineStart: "2px solid", borderColor: "divider" } : undefined}
          >
            <EntryView row={row} live={live} afterTool={afterTool} testId={`${testId}-${i}`} />
          </Box>
        ))}
      </Box>
    </Box>
  );
}

function EntryView({ row, live, afterTool, testId }: { row: Row; live: boolean; afterTool?: (id: string) => ReactNode; testId: string }) {
  const { t } = useTranslation();
  const mono = useTheme().typography.fontFamilyMonospace;
  const { entry } = row;
  switch (entry.kind) {
    case "system":
    case "note":
      return <Typography variant="caption" dir="auto" sx={{ color: "text.secondary", display: "block", whiteSpace: "pre-wrap" }}>{entry.text}</Typography>;
    case "user":
      return <UserMessage text={entry.text} testId={testId} />;
    case "text":
      return <MarkdownText markdown={entry.text} headingOffset={3} dense testId={`${testId}-text`} />;
    case "thinking":
      return (
        <Folded summary={t("transcript.thinking")}>
          <Typography variant="body2" dir="auto" sx={{ whiteSpace: "pre-wrap", color: "text.secondary" }}>{entry.text}</Typography>
        </Folded>
      );
    case "tool": {
      const result = row.result;
      const state = result === undefined ? (live ? t("transcript.running") : t("transcript.noOutput")) : result.is_error ? t("transcript.failed") : null;
      return (
        <Box>
          <Typography variant="body2" dir="ltr" sx={{ fontFamily: mono, color: "text.secondary", overflowWrap: "anywhere" }}>
            <Box component="span" sx={{ fontWeight: 600, color: result?.is_error ? "error.main" : "text.primary" }}>{entry.name}</Box> {entry.summary}
            {state !== null && <Box component="span" dir="auto" sx={{ marginInlineStart: 1, fontFamily: "inherit", fontStyle: "italic" }}>{state}</Box>}
          </Typography>
          {(entry.input !== undefined || result !== undefined) && (
            <Box sx={{ paddingInlineStart: 2 }}>
              {entry.input !== undefined && entry.input !== "" && (
                <Folded summary={t("transcript.input")}><Code text={entry.input} /></Folded>
              )}
              {result !== undefined && (
                <Folded summary={result.is_error ? t("transcript.error") : t("transcript.output")} error={result.is_error}>
                  <Code text={result.text} />
                </Folded>
              )}
            </Box>
          )}
          {afterTool !== undefined && entry.id !== "" && afterTool(entry.id)}
        </Box>
      );
    }
    case "tool_result":
      return (
        <Folded summary={entry.is_error ? t("transcript.error") : t("transcript.output")} error={entry.is_error}>
          <Code text={entry.text} />
        </Folded>
      );
    case "result":
      return (
        <Box sx={{ borderTop: 1, borderColor: "divider", pt: 1 }} data-testid={`${testId}-result`}>
          <Typography variant="caption" sx={{ color: entry.is_error ? "error.main" : "text.secondary" }}>
            {entry.is_error ? t("transcript.endedError") : t("transcript.ended")}
          </Typography>
          {entry.text !== "" && <MarkdownText markdown={entry.text} headingOffset={3} dense testId={`${testId}-result-text`} />}
        </Box>
      );
  }
}

function UserMessage({ text, testId }: { text: string; testId: string }) {
  const { t } = useTranslation();
  const [all, setAll] = useState(false);
  const long = text.length > LONG_USER;
  return (
    <Box sx={{ borderInlineStart: "3px solid", borderColor: "primary.main", paddingInlineStart: 1.5 }} data-testid={`${testId}-user`}>
      <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("transcript.user")}</Typography>
      <Typography variant="body2" dir="auto" sx={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
        {long && !all ? `${text.slice(0, LONG_USER)}…` : text}
      </Typography>
      {long && (
        <Button size="small" onClick={() => setAll((v) => !v)} data-testid={`${testId}-user-more`}>
          {all ? t("transcript.showLess") : t("transcript.showAll", { count: text.length })}
        </Button>
      )}
    </Box>
  );
}

function Folded({ summary, error = false, children }: { summary: string; error?: boolean; children: ReactNode }) {
  return (
    <Box component="details">
      <Box component="summary" sx={{ cursor: "pointer", color: error ? "error.main" : "text.secondary", typography: "caption" }}>{summary}</Box>
      {children}
    </Box>
  );
}

function Code({ text }: { text: string }) {
  const mono = useTheme().typography.fontFamilyMonospace;
  return (
    <Box component="pre" dir="ltr" sx={{ m: 0, mt: 0.5, fontFamily: mono, fontSize: "caption.fontSize", whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: 360, overflowY: "auto" }}>
      {text}
    </Box>
  );
}
