import Box from "@mui/material/Box";

import type { GalleryModule } from "../../../gallery/types";
import WithState from "../../../gallery/WithState";
import SliderField from "./SliderField";

const gallery: GalleryModule = {
  section: "forms",
  title: "SliderField",
  demos: [
    {
      name: "The number as its value",
      render: () => (
        <Box sx={{ maxWidth: 360 }}>
          <WithState initial={12}>
            {(depth, setDepth) => <SliderField label="Depth" value={depth} onChange={setDepth} min={1} max={24} testId="gallery-slider-depth" />}
          </WithState>
        </Box>
      ),
    },
    {
      name: "The caller's value words",
      render: () => (
        <Box sx={{ maxWidth: 360 }}>
          <WithState initial={1000}>
            {(ms, setMs) => (
              <SliderField
                label="Time limit"
                value={ms}
                onChange={setMs}
                min={0}
                max={10000}
                step={250}
                valueLabel={ms === 0 ? "off" : `${(ms / 1000).toFixed(2)} s`}
                testId="gallery-slider-time"
              />
            )}
          </WithState>
        </Box>
      ),
    },
    {
      name: "Disabled, with a notice",
      render: () => (
        <Box sx={{ maxWidth: 360 }}>
          <SliderField label="Threads" value={1} onChange={() => {}} min={1} max={1} disabled notice="Fixed at 1 in this build." testId="gallery-slider-off" />
        </Box>
      ),
    },
    {
      name: "Marked, with a help caption — the marks are the slider's own values, so a drag or a key lands on one",
      render: () => (
        <Box sx={{ maxWidth: 360 }}>
          <WithState initial={8}>
            {(slot, setSlot) => (
              <SliderField
                label="Hash (MB)"
                value={slot}
                onChange={setSlot}
                min={0}
                max={8}
                marks={[
                  { value: 0, label: "128" },
                  { value: 2, label: "256" },
                  { value: 4, label: "512" },
                  { value: 6, label: "1024" },
                  { value: 8, label: "2048" },
                ]}
                help="Memory the workers may use"
                testId="gallery-slider-marks"
              />
            )}
          </WithState>
        </Box>
      ),
    },
    {
      name: "With a number box at its end — a value typed, held to the bounds, the slider and the box in step",
      render: () => (
        <Box sx={{ maxWidth: 360 }}>
          <WithState initial={20}>
            {(depth, setDepth) => (
              <SliderField
                label="Depth"
                value={depth}
                onChange={setDepth}
                min={1}
                max={40}
                input={{ label: "Depth, typed", value: depth, onChange: setDepth, min: 1, max: 40 }}
                testId="gallery-slider-number"
              />
            )}
          </WithState>
        </Box>
      ),
    },
    {
      name: "A number box in a unit of its own, off on its own — the slider on its last mark, which has no number",
      render: () => (
        <Box sx={{ maxWidth: 360 }}>
          <SliderField
            label="Time limit"
            value={4}
            onChange={() => {}}
            min={0}
            max={4}
            marks={[
              { value: 0, label: "0" },
              { value: 1, label: "5" },
              { value: 2, label: "10" },
              { value: 3, label: "30" },
              { value: 4, label: "∞" },
            ]}
            input={{ label: "Time limit in seconds", value: undefined, onChange: () => {}, min: 0, max: 30, step: 0.1, unit: "s", emptyText: "∞", disabled: true }}
            testId="gallery-slider-number-off"
          />
        </Box>
      ),
    },
  ],
};

export default gallery;
