import ButtonBase from "@mui/material/ButtonBase";
import Box from "@mui/material/Box";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";

import type { VisibleLabel } from "../../a11y";
import { seriesColor } from "../seriesColor";

/** Who sits in a seat: a name under the avatar, a short mark in it, and a series slot for its colour. */
export type SeatTableOccupant = {
  /** Shown under the avatar, as written (a reader's own words: `dir="auto"`). */
  name: string;
  /** One to three characters drawn in the avatar ("Op"). */
  mark: string;
  /** The avatar ring's series slot (`seriesColor`): give the same kind of occupant the same slot. */
  slot: number;
};

export type SeatTableSeat = {
  id: string;
  /** The seat's own name, under its occupant ("Executor"). */
  role: VisibleLabel;
  /** Who sits there; `null` is an empty seat, drawn dashed. */
  occupant: SeatTableOccupant | null;
  /** What an empty seat says under it ("built-in default"). */
  emptyLabel: VisibleLabel;
  /** The seat's accessible name as a button ("Executor: opus-high. Choose its profile"). */
  label: string;
  /** A line shown on hover and focus, read with the seat. */
  hint?: string;
};

export type SeatTableProps = {
  /** Drawn on the table: what the table is (a team's name), as written. */
  title: string;
  /** The figure's accessible name ("Team acme, 4 seats"). */
  label: string;
  seats: readonly SeatTableSeat[];
  /** A mark on the table under its title ("Default"); absent, none. */
  badge?: VisibleLabel;
  /** A seat's click, Enter or Space, with the seat as the anchor (a menu hangs from it). Absent: the seats are read only. */
  onSeatSelect?: (seatId: string, anchor: HTMLElement) => void;
  /** The seat whose menu is open (`aria-expanded`). */
  expandedSeat?: string | null;
  /** Seats drawn but not operable (a save under way). */
  disabled?: boolean;
  /** The square's side in px at most. Default 360. */
  size?: number;
  testId: string;
};

const SEAT_W = 112; // px: a seat's box, its labels included
const AVATAR = 44; // px: the avatar's diameter
const TABLE_R = 24; // % of the side
const SEAT_R = 37; // % of the side: where the seats' centres sit
const CHAIR_R = 8.5; // % of the side: the chair drawn under an avatar

/** Where seat `i` of `n` sits, in % of the square: the first at the top, then clockwise (mirrored under RTL). */
const place = (i: number, n: number) => {
  const angle = -Math.PI / 2 + (2 * Math.PI * i) / n;
  return { x: 50 + SEAT_R * Math.cos(angle), y: 50 + SEAT_R * Math.sin(angle) };
};

/**
 * **A round table and its seats** — a group drawn as a table with a seat per member around it: a filled seat shows
 * its occupant's avatar (a mark in a ring of its series colour) with the name and the seat's role under it, an empty
 * one a dashed ring and what it falls back to. Any number of seats, spread evenly from the top. With `onSeatSelect`,
 * each seat is a button (click, Enter, Space) that a menu can hang from; without it, the seats are read only. The
 * table and chairs are an SVG; the seats are HTML over it, so they mirror under RTL and carry the focus ring.
 * Domain-free.
 */
function SeatTable({ title, label, seats, badge, onSeatSelect, expandedSeat = null, disabled = false, size = 360, testId }: SeatTableProps) {
  const theme = useTheme();
  const palette = theme.vars?.palette ?? theme.palette;
  const n = seats.length;
  const placed = seats.map((seat, i) => ({ seat, ...place(i, n) }));
  return (
    <Box
      role="group"
      aria-label={label}
      data-testid={testId}
      sx={{ py: 6, px: 2, display: "flex", justifyContent: "center", overflow: "hidden" }}
    >
      <Box sx={{ position: "relative", width: "100%", maxWidth: size, aspectRatio: "1 / 1" }}>
        <svg viewBox="0 0 100 100" width="100%" height="100%" aria-hidden="true" style={{ position: "absolute", inset: 0 }}>
          {placed.map(({ seat, x, y }) => (
            <circle key={seat.id} cx={x} cy={y} r={CHAIR_R} fill={palette.background.sunken} stroke={palette.divider} strokeWidth={0.4} />
          ))}
          <circle
            data-testid={`${testId}-table`}
            cx={50}
            cy={50}
            r={TABLE_R}
            fill={palette.background.sunken}
            stroke={palette.primary.main}
            strokeWidth={0.6}
          />
        </svg>
        <Box
          sx={{
            position: "absolute",
            inset: 0,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            gap: 0.5,
            pointerEvents: "none",
          }}
        >
          <Typography
            variant="subtitle2"
            component="p"
            dir="auto"
            data-testid={`${testId}-title`}
            sx={{ maxWidth: `${TABLE_R * 1.6}%`, textAlign: "center", overflowWrap: "anywhere", fontWeight: 600, m: 0 }}
          >
            {title}
          </Typography>
          {badge !== undefined && (
            <Box
              data-testid={`${testId}-badge`}
              sx={{
                px: 1,
                borderRadius: 999,
                border: 1,
                borderColor: "primary.main",
                color: "primary.main",
                typography: "caption",
                fontWeight: 600,
              }}
            >
              {badge}
            </Box>
          )}
        </Box>
        <Box component="ul" sx={{ listStyle: "none", m: 0, p: 0 }}>
          {placed.map(({ seat, x, y }) => {
            // A seat above the table has its words above its avatar, so they never cover the table.
            const above = y < 45;
            const seatId = `${testId}-seat-${seat.id}`;
            const avatar = (
              <Box
                aria-hidden="true"
                data-testid={`${seatId}-avatar`}
                data-filled={seat.occupant !== null}
                sx={{
                  width: AVATAR,
                  height: AVATAR,
                  flex: "none",
                  borderRadius: "50%",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  bgcolor: "background.paper",
                  ...(seat.occupant !== null
                    ? { border: "3px solid", borderColor: seriesColor(theme, seat.occupant.slot) }
                    : { border: "2px dashed", borderColor: "text.secondary" }),
                }}
              >
                {seat.occupant !== null && (
                  <Typography variant="body2" component="span" dir="ltr" sx={{ fontWeight: 700, color: "text.primary" }}>
                    {seat.occupant.mark}
                  </Typography>
                )}
              </Box>
            );
            const words = (
              <Box sx={{ display: "flex", flexDirection: "column", alignItems: "center", maxWidth: "100%", minWidth: 0 }}>
                {seat.occupant !== null ? (
                  <Typography
                    variant="caption"
                    component="span"
                    dir="auto"
                    data-testid={`${seatId}-name`}
                    sx={{ color: "text.primary", maxWidth: "100%", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
                  >
                    {seat.occupant.name}
                  </Typography>
                ) : (
                  <Typography variant="caption" component="span" data-testid={`${seatId}-empty`} sx={{ color: "text.secondary", fontStyle: "italic" }}>
                    {seat.emptyLabel}
                  </Typography>
                )}
                <Typography variant="caption" component="span" data-testid={`${seatId}-role`} sx={{ color: "text.secondary", fontWeight: 600 }}>
                  {seat.role}
                </Typography>
              </Box>
            );
            const body = above ? <>{words}{avatar}</> : <>{avatar}{words}</>;
            const content = onSeatSelect !== undefined ? (
              <ButtonBase
                aria-label={seat.label}
                aria-haspopup="menu"
                aria-expanded={expandedSeat === seat.id}
                disabled={disabled}
                onClick={(event) => onSeatSelect(seat.id, event.currentTarget)}
                data-testid={seatId}
                sx={(t) => ({
                  width: "100%",
                  display: "flex",
                  flexDirection: "column",
                  alignItems: "center",
                  gap: 0.5,
                  p: 0.5,
                  borderRadius: 1,
                  "&:hover": { bgcolor: "action.hover" },
                  "&:focus-visible": t.mixins.focusRing ?? {},
                })}
              >
                {body}
              </ButtonBase>
            ) : (
              <Box data-testid={seatId} sx={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 0.5, p: 0.5 }}>
                {body}
              </Box>
            );
            return (
              <Box
                component="li"
                key={seat.id}
                sx={{
                  position: "absolute",
                  width: SEAT_W,
                  insetInlineStart: `calc(${x.toFixed(2)}% - ${SEAT_W / 2}px)`,
                  // The avatar's centre on the seat's place: from the top below the table, from the bottom above it.
                  ...(above
                    ? { bottom: `calc(${(100 - y).toFixed(2)}% - ${AVATAR / 2 + 4}px)` }
                    : { top: `calc(${y.toFixed(2)}% - ${AVATAR / 2 + 4}px)` }),
                }}
              >
                {seat.hint !== undefined ? (
                  <Tooltip title={seat.hint} describeChild placement={above ? "top" : "bottom"}>
                    {content}
                  </Tooltip>
                ) : content}
              </Box>
            );
          })}
        </Box>
      </Box>
    </Box>
  );
}

export default SeatTable;
