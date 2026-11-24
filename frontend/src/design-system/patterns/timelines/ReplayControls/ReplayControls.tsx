import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import PauseRounded from "@mui/icons-material/PauseRounded";
import PlayArrowRounded from "@mui/icons-material/PlayArrowRounded";
import SkipNextRounded from "@mui/icons-material/SkipNextRounded";
import SkipPreviousRounded from "@mui/icons-material/SkipPreviousRounded";

import { SelectField, SliderField } from "../../../components/forms";
import { IconAction } from "../../../components/toolbars";
import { formatTick, type TimeInterval } from "../TimeAxis/timeScale";
import useReplayClock from "./useReplayClock";

export type ReplayControlsProps = {
  range: TimeInterval;
  value: number;
  onChange: (t: number) => void;
  playing: boolean;
  onPlayingChange: (playing: boolean) => void;
  speed: number;
  onSpeedChange: (speed: number) => void;
  speeds?: readonly number[];
  labels: { play: string; pause: string; speed: string; position: string; toStart: string; toEnd: string };
  testId: string;
};

function ReplayControls({
  range,
  value,
  onChange,
  playing,
  onPlayingChange,
  speed,
  onSpeedChange,
  speeds = [1, 10, 60, 600],
  labels,
  testId,
}: ReplayControlsProps) {
  useReplayClock({ range, value, onChange, playing, onPlayingChange, speed });
  const tickStep = range.end - range.start > 86_400_000 ? 86_400_000 : range.end - range.start > 3_600_000 ? 3_600_000 : 60_000;
  // A real step for the slider's arrow keys: a nice step of about
  // range / 200, and never under a second.
  const NICE_STEPS = [1_000, 5_000, 10_000, 15_000, 30_000, 60_000, 300_000, 600_000, 900_000, 1_800_000, 3_600_000, 10_800_000, 21_600_000, 43_200_000, 86_400_000];
  const sliderStep = NICE_STEPS.find((s) => s >= (range.end - range.start) / 200) ?? NICE_STEPS[NICE_STEPS.length - 1];
  return (
    <Stack direction="row" data-testid={testId} sx={{ gap: 1, alignItems: "flex-end", flexWrap: "wrap" }}>
      <IconAction label={labels.toStart} onClick={() => onChange(range.start)} testId={`${testId}-to-start`}>
        <SkipPreviousRounded fontSize="small" />
      </IconAction>
      <IconAction
        label={playing ? labels.pause : labels.play}
        onClick={() => onPlayingChange(!playing)}
        testId={`${testId}-play`}
      >
        {playing ? <PauseRounded fontSize="small" /> : <PlayArrowRounded fontSize="small" />}
      </IconAction>
      <IconAction label={labels.toEnd} onClick={() => onChange(range.end)} testId={`${testId}-to-end`}>
        <SkipNextRounded fontSize="small" />
      </IconAction>
      <Box sx={{ flex: 1, minWidth: 160 }}>
        <SliderField
          label={labels.position}
          value={value}
          onChange={onChange}
          min={range.start}
          max={range.end}
          step={sliderStep}
          valueLabel={formatTick(value, tickStep)}
          valueText={formatTick(value, tickStep)}
          testId={`${testId}-position`}
        />
      </Box>
      <SelectField
        label={labels.speed}
        value={String(speed)}
        onChange={(next) => onSpeedChange(Number(next))}
        options={speeds.map((s) => ({ value: String(s), label: `${s}×` }))}
        testId={`${testId}-speed`}
      />
    </Stack>
  );
}

export default ReplayControls;
