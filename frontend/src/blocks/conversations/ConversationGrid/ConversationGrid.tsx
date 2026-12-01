import { useEffect, useRef, type ReactNode } from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import Chip from "@mui/material/Chip";
import Typography from "@mui/material/Typography";

import { AttentionMark, attentionEdge, StateBadge, type StateBadgeState } from "../../../design-system/components/feedback";

/** One line of a conversation as a tile shows it: what kind it is (an agent's words, a tool call, its result, an
 * error) and its text, one line. */
export type ConversationLine = { id: string; kind: "text" | "tool" | "result" | "user" | "error"; text: string };

export type ConversationTile = {
  /** The run's id (or any key): `onOpen` gets it back. */
  id: number | string;
  /** What it is ("Backend", "Plan step"), the tile's heading. */
  name: string;
  /** Its role or seat ("Reviewer"), a chip; absent, none. */
  role?: string;
  state: StateBadgeState;
  /** The state's word ("Running", "Waiting for you"). */
  stateLabel: string;
  /** Its figures, formatted by the screen ("1.2M tokens", "$0.42", "4 min"): a figure not measured is left out. */
  figures: readonly string[];
  /** Its lines, oldest first; the tile shows the last `maxLines`. */
  lines: readonly ConversationLine[];
  /** A line about it under the figures ("Paused: the 5-hour window, resumes at 18:00"). */
  note?: ReactNode;
  /** Its pending cards, answerable in place: the screen's (it knows how to answer them). */
  cards?: ReactNode;
  /**
   * It waits on the user (a run's pending ask): the tile is marked (`AttentionMark`'s edge, and its icon named
   * `label`, "Waits on an ask") and shows `line` under its heading (the ask's first line). Absent, it isn't marked.
   */
  attention?: { label: string; line?: ReactNode };
  /**
   * The id its cards' region carries (focusable, `tabIndex={-1}`), so a link elsewhere on the page can lead to them
   * and move the focus there. Absent, the region has none.
   */
  cardsId?: string;
};

export type ConversationGridProps = {
  tiles: readonly ConversationTile[];
  /** The open button's words for one tile ("Open Backend's transcript"). */
  openLabel: (tile: ConversationTile) => string;
  onOpen: (id: ConversationTile["id"]) => void;
  /** The lines' region name for one tile ("Backend's last lines"). */
  linesLabel: (tile: ConversationTile) => string;
  /** What a tile with no line yet says ("Nothing yet"). */
  noLinesLabel: string;
  /** What the grid says with no tile at all. */
  emptyLabel: string;
  /** The grid's name ("The job's conversations"). */
  ariaLabel: string;
  /** How many of a tile's last lines it shows (default 8). */
  maxLines?: number;
  testId: string;
};

const LINE_COLOR: Record<ConversationLine["kind"], string> = {
  text: "text.primary",
  user: "text.primary",
  tool: "info.main",
  result: "text.secondary",
  error: "error.main",
};

function Lines({ tile, maxLines, label, noLinesLabel, testId }: { tile: ConversationTile; maxLines: number; label: string; noLinesLabel: string; testId: string }) {
  const box = useRef<HTMLDivElement>(null);
  const shown = tile.lines.slice(-maxLines);
  const last = shown.at(-1)?.id;
  // The newest line in view as it arrives.
  useEffect(() => {
    if (box.current !== null) box.current.scrollTop = box.current.scrollHeight;
  }, [last]);
  return (
    <Box
      ref={box}
      role="log"
      aria-label={label}
      aria-live={tile.state === "running" ? "polite" : "off"}
      tabIndex={0}
      data-testid={`${testId}-lines`}
      sx={(theme) => ({
        height: 168,
        overflowY: "auto",
        bgcolor: "background.default",
        borderRadius: 1,
        px: 1,
        py: 0.5,
        fontFamily: theme.typography.fontFamilyMonospace ?? "monospace",
        fontSize: "0.75rem",
        "&:focus-visible": { ...theme.mixins.focusRing },
      })}
    >
      {shown.length === 0 ? (
        <Typography variant="caption" sx={{ color: "text.secondary" }}>{noLinesLabel}</Typography>
      ) : (
        shown.map((line) => (
          <Box
            key={line.id}
            dir="auto"
            data-kind={line.kind}
            sx={{ color: LINE_COLOR[line.kind], whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}
          >
            {line.text}
          </Box>
        ))
      )}
    </Box>
  );
}

/**
 * **Several conversations side by side, live** — a tile per conversation (a job's manager steps and agents, an
 * issue's runs): its name, its role, its state, its figures, its last lines as they come, a note, its cards answerable
 * in place, and a button that opens its full transcript. A tile that waits on the user (`attention`) is marked, and its
 * cards' region can carry an id a link on the page leads to (`cardsId`). Presentational: the screen follows the runs (one events
 * stream for all of them) and maps each to a tile; the cards are the screen's own component, in the tile's slot.
 */
function ConversationGrid({ tiles, openLabel, onOpen, linesLabel, noLinesLabel, emptyLabel, ariaLabel, maxLines = 8, testId }: ConversationGridProps) {
  if (tiles.length === 0) {
    return (
      <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-empty`}>{emptyLabel}</Typography>
    );
  }
  return (
    <Box
      role="list"
      aria-label={ariaLabel}
      data-testid={testId}
      sx={{ display: "grid", gap: 2, gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 340px), 1fr))" }}
    >
      {tiles.map((tile) => {
        const id = `${testId}-${tile.id}`;
        return (
          <Card key={tile.id} role="listitem" variant="outlined" data-testid={id} data-state={tile.state}
            data-attention={tile.attention !== undefined ? "true" : undefined}
            sx={(theme) => ({ p: 1.5, display: "flex", flexDirection: "column", gap: 1, minWidth: 0, ...(tile.attention !== undefined && attentionEdge(theme)) })}>
            <Box sx={{ display: "flex", alignItems: "center", gap: 1, minWidth: 0 }}>
              <Typography variant="subtitle2" component="h3" dir="auto" sx={{ fontWeight: 700, flexGrow: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {tile.name}
              </Typography>
              {tile.attention !== undefined && <AttentionMark label={tile.attention.label} testId={`${id}-attention`} />}
              {tile.role !== undefined && <Chip size="small" variant="outlined" label={tile.role} data-testid={`${id}-role`} />}
              <StateBadge state={tile.state} label={tile.stateLabel} variant="text" testId={`${id}-state`} />
            </Box>
            {tile.attention?.line !== undefined && (
              <Typography variant="body2" dir="auto" data-testid={`${id}-attention-line`}
                sx={{ fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {tile.attention.line}
              </Typography>
            )}
            {tile.figures.length > 0 && (
              <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${id}-figures`}>
                <span dir="ltr">{tile.figures.join(" · ")}</span>
              </Typography>
            )}
            {tile.note !== undefined && (
              <Typography variant="caption" sx={{ color: "warning.main" }} data-testid={`${id}-note`}>{tile.note}</Typography>
            )}
            <Lines tile={tile} maxLines={maxLines} label={linesLabel(tile)} noLinesLabel={noLinesLabel} testId={id} />
            {tile.cards !== undefined && (
              <Box id={tile.cardsId} tabIndex={tile.cardsId !== undefined ? -1 : undefined} data-testid={`${id}-cards`}
                sx={(theme) => ({ borderRadius: 1, "&:focus-visible": { ...theme.mixins.focusRing } })}>
                {tile.cards}
              </Box>
            )}
            <Box>
              <Button size="small" onClick={() => onOpen(tile.id)} aria-label={openLabel(tile)} data-testid={`${id}-open`}>
                {openLabel(tile)}
              </Button>
            </Box>
          </Card>
        );
      })}
    </Box>
  );
}

export default ConversationGrid;
