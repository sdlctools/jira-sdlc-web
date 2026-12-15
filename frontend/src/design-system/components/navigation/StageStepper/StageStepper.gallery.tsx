import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import type { GalleryModule } from "../../../gallery/types";
import WithState from "../../../gallery/WithState";
import StageStepper from "./StageStepper";

const STATES = {
  done: "Done",
  running: "In progress",
  failed: "Failed",
  warning: "Needs you",
  waiting: "Still to come",
  skipped: "Skipped",
  unknown: "Unknown",
};

const gallery: GalleryModule<"navigation"> = {
  section: "navigation",
  title: "StageStepper",
  demos: [
    {
      name: "Under way: done, now running, still to come",
      render: () => (
        <StageStepper
          ariaLabel="Order stages"
          stateLabels={STATES}
          items={[
            { id: "placed", label: "Placed", state: "done", detail: "May 3 · Dana" },
            { id: "packed", label: "Packed", state: "done", detail: "May 4 · 2 tries" },
            { id: "shipped", label: "Shipped", state: "running", current: true, detail: "On its way" },
            { id: "delivered", label: "Delivered", state: "waiting" },
          ]}
          testId="gallery-stage-stepper"
        />
      ),
    },
    {
      name: "The reader's turn: an action on the current stage",
      render: () => (
        <StageStepper
          ariaLabel="Review stages"
          stateLabels={STATES}
          items={[
            { id: "draft", label: "Draft", state: "done" },
            { id: "check", label: "בדיקה", state: "skipped", detail: "Not needed for a draft" },
            { id: "sign", label: "Sign", state: "warning", current: true, detail: "Waiting for you", action: { label: "Sign it", link: { href: "#sign" } } },
            { id: "send", label: "Send", state: "waiting" },
          ]}
          testId="gallery-stage-stepper-action"
        />
      ),
    },
    {
      name: "Failed, and unknown",
      render: () => (
        <StageStepper
          ariaLabel="Import stages"
          stateLabels={STATES}
          items={[
            { id: "read", label: "Read", state: "unknown", detail: "Not recorded" },
            { id: "convert", label: "Convert", state: "failed", current: true, detail: "row 12: not a date", action: { label: "Try again", onClick: () => undefined } },
            { id: "save", label: "Save", state: "waiting" },
          ]}
          testId="gallery-stage-stepper-failed"
        />
      ),
    },
    {
      name: "Stages that open a summary",
      render: () => (
        <WithState initial="">
          {(opened, setOpened) => (
            <Box>
              <StageStepper
                ariaLabel="Build stages"
                stateLabels={STATES}
                items={[
                  { id: "fetch", label: "Fetch", state: "done", detail: "3 runs", onSelect: () => setOpened("Fetch") },
                  { id: "build", label: "Build", state: "done", onSelect: () => setOpened("Build") },
                  { id: "test", label: "Test", state: "running", current: true, onSelect: () => setOpened("Test") },
                  { id: "ship", label: "Ship", state: "waiting" },
                ]}
                testId="gallery-stage-stepper-select"
              />
              <Typography variant="body2" sx={{ mt: 1, color: "text.secondary" }}>{opened === "" ? "Pick a stage" : `Opened: ${opened}`}</Typography>
            </Box>
          )}
        </WithState>
      ),
    },
    {
      name: "Many stages wrap on a narrow frame",
      render: () => (
        <Box sx={{ maxWidth: 420 }}>
          <StageStepper
            ariaLabel="Long process"
            stateLabels={STATES}
            items={["One", "Two", "Three", "Four", "Five", "Six", "Seven"].map((label, i) => ({
              id: label.toLowerCase(),
              label,
              state: i < 3 ? ("done" as const) : i === 3 ? ("running" as const) : ("waiting" as const),
              current: i === 3,
            }))}
            testId="gallery-stage-stepper-wrap"
          />
        </Box>
      ),
    },
  ],
};

export default gallery;
