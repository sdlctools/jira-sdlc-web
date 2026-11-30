import type { ReactNode } from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import ButtonBase from "@mui/material/ButtonBase";
import Typography from "@mui/material/Typography";
import QuestionMarkRounded from "@mui/icons-material/QuestionMarkRounded";
import RemoveRounded from "@mui/icons-material/RemoveRounded";

import { STATE_PALETTE } from "../../feedback";
import { linkProps, type LinkTarget } from "../../link";
import { StatusTimelineDot, type StatusTimelineState } from "../../lists";

/**
 * Where a stage is: the timeline's five (`done`, `running`, `failed`, `warning` — under way and waiting on the reader —,
 * `waiting`: not reached yet), and two of its own: `skipped` (passed over, on purpose) and `unknown` (nothing says).
 */
export type StageStepperState = StatusTimelineState | "skipped" | "unknown";

/** What a stage asks the reader to do: its words, and where they go (a link) or what they do. */
export type StageStepperAction = { label: string; link?: LinkTarget; onClick?: () => void };

export type StageStepperItem = {
  /** Stable: its test id is `<testId>-<id>`. */
  id: string;
  label: ReactNode;
  state: StageStepperState;
  /** The stage the flow is at: `aria-current="step"`, drawn raised. */
  current?: boolean;
  /** A line under its state (when and who, why it was skipped, what is going). */
  detail?: ReactNode;
  /** The reader's next step, under the stage. */
  action?: StageStepperAction;
  /** The stage opens something of its own (a summary): its name and state become a button. */
  onSelect?: () => void;
};

export type StageStepperProps = {
  items: readonly StageStepperItem[];
  /** The words for each state, read after the stage's name. */
  stateLabels: Record<StageStepperState, string>;
  /** The list's accessible name ("The issue's stages"). */
  ariaLabel: string;
  /** The list's test id; each stage `<testId>-<id>` (its state in `data-state`, `data-current`), its button
   * `<testId>-<id>-open`, its action `<testId>-<id>-action`, the line to the next `<testId>-<id>-connector`
   * (`data-reached`). */
  testId: string;
};

function StepDot({ state }: { state: StageStepperState }) {
  if (state !== "skipped" && state !== "unknown") return <StatusTimelineDot state={state} />;
  const Icon = state === "skipped" ? RemoveRounded : QuestionMarkRounded;
  return (
    <Box
      aria-hidden
      sx={{
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        flex: "none",
        width: 20,
        height: 20,
        borderRadius: "50%",
        boxSizing: "border-box",
        fontSize: 14,
        color: STATE_PALETTE.cancelled,
        border: "2px dashed",
        borderColor: STATE_PALETTE.cancelled,
      }}
    >
      <Icon fontSize="inherit" />
    </Box>
  );
}

/** The line between two dots is the state palette's done colour as far as the process has reached: the stage before it
 * passed (done, skipped, or unknown: gone by unrecorded) and the stage after it reached (anything but `waiting`). */
const reached = (before: StageStepperState, after: StageStepperState) =>
  (before === "done" || before === "skipped" || before === "unknown") && after !== "waiting";

/**
 * **A horizontal stepper**: a process's stages across the page, a dot each (the timeline's colours and marks, plus
 * `skipped` and `unknown`), joined by a line (green as far as the process has reached), the stage's name and state in words under it, then a detail line and
 * the reader's next step. The stage the flow is at is `current` (`aria-current="step"`, raised). A stage that opens
 * something (`onSelect`) is a button; its action is a link or a button of its own, beside it, never inside. On a
 * narrow window the stages wrap onto more rows. Logical layout: it mirrors in RTL.
 */
function StageStepper({ items, stateLabels, ariaLabel, testId }: StageStepperProps) {
  const line = (on: boolean, hidden: boolean, id?: string) => (
    <Box
      aria-hidden
      data-testid={id}
      data-reached={id !== undefined ? String(on) : undefined}
      sx={{ flex: 1, height: 2, bgcolor: hidden ? "transparent" : on ? STATE_PALETTE.done : "divider" }}
    />
  );
  return (
    <Box
      component="ol"
      aria-label={ariaLabel}
      data-testid={testId}
      sx={{ display: "flex", flexWrap: "wrap", rowGap: 1.5, listStyle: "none", m: 0, p: 0 }}
    >
      {items.map((item, i) => {
        const words = (
          <>
            <Typography variant="body2" component="span" sx={{ display: "block", fontWeight: item.current ? 700 : 600, lineHeight: 1.3 }}>
              {item.label}
            </Typography>
            <Typography variant="caption" component="span" sx={{ display: "block", color: "text.secondary", lineHeight: 1.3 }}>
              {stateLabels[item.state]}
            </Typography>
          </>
        );
        return (
          <Box
            component="li"
            key={item.id}
            aria-current={item.current ? "step" : undefined}
            data-testid={`${testId}-${item.id}`}
            data-state={item.state}
            data-current={item.current ? "true" : undefined}
            sx={{ flex: "1 1 120px", minWidth: 120, maxWidth: 240, display: "flex", flexDirection: "column", alignItems: "center", textAlign: "center" }}
          >
            <Box sx={{ display: "flex", alignItems: "center", width: "100%", mb: 0.5 }}>
              {line(i > 0 && reached(items[i - 1].state, item.state), i === 0)}
              <Box
                sx={{
                  display: "flex",
                  p: 0.25,
                  borderRadius: "50%",
                  outline: item.current ? "2px solid" : undefined,
                  outlineColor: item.current ? "primary.main" : undefined,
                }}
              >
                <StepDot state={item.state} />
              </Box>
              {line(i < items.length - 1 && reached(item.state, items[i + 1].state), i === items.length - 1,
                i < items.length - 1 ? `${testId}-${item.id}-connector` : undefined)}
            </Box>
            {item.onSelect !== undefined ? (
              <ButtonBase
                onClick={item.onSelect}
                data-testid={`${testId}-${item.id}-open`}
                sx={(theme) => ({
                  display: "block",
                  minHeight: 24,
                  px: 0.75,
                  py: 0.25,
                  borderRadius: 1,
                  "&:hover": { bgcolor: "action.hover" },
                  "&:focus-visible": theme.mixins.focusRing ?? {},
                })}
              >
                {words}
              </ButtonBase>
            ) : (
              <Box sx={{ px: 0.75, py: 0.25 }}>{words}</Box>
            )}
            {item.detail !== undefined && (
              <Typography variant="caption" component="div" sx={{ color: "text.secondary", px: 0.5, lineHeight: 1.3 }}>
                {item.detail}
              </Typography>
            )}
            {item.action !== undefined && (
              <Button
                size="small"
                variant={item.current ? "contained" : "text"}
                onClick={item.action.onClick}
                {...linkProps(item.action.link)}
                data-testid={`${testId}-${item.id}-action`}
                sx={{ mt: 0.5, minHeight: 24, py: 0.25, lineHeight: 1.3, textTransform: "none" }}
              >
                {item.action.label}
              </Button>
            )}
          </Box>
        );
      })}
    </Box>
  );
}

export default StageStepper;
