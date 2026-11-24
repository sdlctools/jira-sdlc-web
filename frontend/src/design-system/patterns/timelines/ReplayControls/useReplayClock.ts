import { useEffect, useRef } from "react";

import type { TimeInterval } from "../TimeAxis/timeScale";

/** Advances `value` by speed × real time while `playing`; stops (playing → false) at range.end. */
export function useReplayClock(opts: {
  range: TimeInterval;
  value: number;
  onChange: (t: number) => void;
  playing: boolean;
  onPlayingChange: (p: boolean) => void;
  speed: number;
}): void {
  const ref = useRef(opts);
  useEffect(() => {
    ref.current = opts;
  });
  const { playing, range } = opts;

  useEffect(() => {
    if (!playing) return undefined;
    // The clock lives here, not in the incoming `value`: a slow parent
    // render must not hand back a stale value and lose the time since.
    // It resyncs only when the incoming value is not the last one this
    // clock emitted — a scrub by the reader.
    let clock = ref.current.value;
    let lastEmitted = clock;
    let lastIncoming = clock;
    if (clock >= range.end) {
      // Play at the end rewinds first; lastIncoming stays at the end
      // value so the not-yet-rendered parent is not read as a scrub.
      clock = range.start;
      lastEmitted = clock;
      ref.current.onChange(clock);
    }
    let last = Date.now();
    let stopped = false;
    const id = setInterval(() => {
      if (stopped) return;
      const current = ref.current;
      // A changed incoming value that is not this clock's own last
      // emission is a scrub; an unchanged one is just a slow render.
      if (current.value !== lastIncoming && current.value !== lastEmitted) {
        clock = current.value;
        lastEmitted = clock;
        lastIncoming = clock;
        last = Date.now();
        return;
      }
      lastIncoming = current.value;
      const nowMs = Date.now();
      const elapsed = nowMs - last;
      last = nowMs;
      if (elapsed <= 0) return;
      clock += elapsed * current.speed;
      if (clock >= current.range.end) {
        clock = current.range.end;
        lastEmitted = clock;
        stopped = true;
        current.onChange(clock);
        current.onPlayingChange(false);
      } else {
        lastEmitted = clock;
        current.onChange(clock);
      }
    }, 50);
    return () => clearInterval(id);
  }, [playing, range.start, range.end]);
}

export default useReplayClock;
