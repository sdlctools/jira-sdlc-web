import type { GalleryModule } from "../../../gallery/types";
import WithState from "../../../gallery/WithState";
import type { PatternSectionId } from "../../sections";
import ReplayControls from "./ReplayControls";

const LABELS = { play: "Play", pause: "Pause", speed: "Speed", position: "Position", toStart: "To start", toEnd: "To end" };

const gallery: GalleryModule<PatternSectionId> = {
  section: "timelines",
  title: "ReplayControls",
  demos: [
    {
      name: "Replay over one hour (live)",
      render: () => (
        <WithState initial={{ value: 0, playing: false, speed: 60 }}>
          {(state, setState) => (
            <ReplayControls
              range={{ start: 0, end: 3_600_000 }}
              value={state.value}
              onChange={(value) => setState({ ...state, value })}
              playing={state.playing}
              onPlayingChange={(playing) => setState({ ...state, playing })}
              speed={state.speed}
              onSpeedChange={(speed) => setState({ ...state, speed })}
              labels={LABELS}
              testId="gallery-replay"
            />
          )}
        </WithState>
      ),
    },
    {
      name: "Paused mid-way, Hebrew labels — הפעלה",
      render: () => (
        <WithState initial={{ value: 1_800_000, playing: false, speed: 10 }}>
          {(state, setState) => (
            <ReplayControls
              range={{ start: 0, end: 3_600_000 }}
              value={state.value}
              onChange={(value) => setState({ ...state, value })}
              playing={state.playing}
              onPlayingChange={(playing) => setState({ ...state, playing })}
              speed={state.speed}
              onSpeedChange={(speed) => setState({ ...state, speed })}
              labels={{ play: "הפעלה", pause: "השהיה", speed: "מהירות", position: "מיקום", toStart: "להתחלה", toEnd: "לסוף" }}
              testId="gallery-replay-he"
            />
          )}
        </WithState>
      ),
    },
  ],
};

export default gallery;
