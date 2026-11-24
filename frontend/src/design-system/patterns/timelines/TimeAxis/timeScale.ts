export type TimeInterval = { start: number; end: number };

const NICE_STEPS_MS: readonly number[] = [
  1_000, 5_000, 10_000, 15_000, 30_000, 60_000, 300_000, 600_000, 900_000, 1_800_000, 3_600_000, 10_800_000, 21_600_000,
  43_200_000, 86_400_000,
];

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"] as const;

const clip = (iv: TimeInterval, range: TimeInterval): TimeInterval | null => {
  const start = Math.max(iv.start, range.start);
  const end = Math.min(iv.end, range.end);
  return end > start ? { start, end } : null;
};

const mergeIntervals = (intervals: readonly TimeInterval[]): TimeInterval[] => {
  const sorted = [...intervals].filter((iv) => iv.end > iv.start).sort((a, b) => a.start - b.start || a.end - b.end);
  const merged: TimeInterval[] = [];
  for (const iv of sorted) {
    const last = merged[merged.length - 1];
    if (last !== undefined && iv.start <= last.end) {
      if (iv.end > last.end) last.end = iv.end;
    } else merged.push({ ...iv });
  }
  return merged;
};

/** Idle stretches longer than `minGapMs` where no interval is active (merged, sorted). */
export function findIdleGaps(intervals: readonly TimeInterval[], range: TimeInterval, minGapMs: number): TimeInterval[] {
  if (range.end <= range.start) return [];
  const clipped = intervals.map((iv) => clip(iv, range)).filter((iv): iv is TimeInterval => iv !== null);
  const merged = mergeIntervals(clipped);
  const gaps: TimeInterval[] = [];
  let cursor = range.start;
  for (const iv of merged) {
    if (iv.start - cursor > minGapMs) gaps.push({ start: cursor, end: iv.start });
    if (iv.end > cursor) cursor = iv.end;
  }
  if (range.end - cursor > minGapMs) gaps.push({ start: cursor, end: range.end });
  return gaps;
}

export type TimeScale = {
  range: TimeInterval;
  width: number;
  gaps: readonly TimeInterval[];
  x(t: number): number;
  invert(px: number): number;
  ticks(target?: number): number[];
};

export function createTimeScale(opts: {
  range: TimeInterval;
  width: number;
  gaps?: readonly TimeInterval[];
  gapWidth?: number;
}): TimeScale {
  const range = { ...opts.range };
  const width = Math.max(0, opts.width);
  const gapWidth = opts.gapWidth ?? 28;
  const clipped = (opts.gaps ?? []).map((g) => clip(g, range)).filter((g): g is TimeInterval => g !== null);
  const gaps = mergeIntervals(clipped);

  type Segment = { kind: "time" | "gap"; start: number; end: number; pxStart: number; pxSize: number };
  const rawSegments: { kind: "time" | "gap"; start: number; end: number }[] = [];
  let cursor = range.start;
  for (const gap of gaps) {
    if (gap.start > cursor) rawSegments.push({ kind: "time", start: cursor, end: gap.start });
    rawSegments.push({ kind: "gap", start: gap.start, end: gap.end });
    cursor = gap.end;
  }
  if (range.end > cursor) rawSegments.push({ kind: "time", start: cursor, end: range.end });
  if (rawSegments.length === 0) rawSegments.push({ kind: "time", start: range.start, end: range.end });

  const visibleDuration = rawSegments.filter((s) => s.kind === "time").reduce((sum, s) => sum + (s.end - s.start), 0);
  const timeWidth = Math.max(0, width - gaps.length * gapWidth);
  const segments: Segment[] = [];
  let px = 0;
  for (const seg of rawSegments) {
    const pxSize =
      seg.kind === "gap" ? gapWidth : visibleDuration > 0 ? ((seg.end - seg.start) / visibleDuration) * timeWidth : 0;
    segments.push({ ...seg, pxStart: px, pxSize });
    px += pxSize;
  }

  const x = (t: number): number => {
    if (segments.length === 0 || width === 0) return 0;
    const clamped = Math.min(Math.max(t, range.start), range.end);
    for (const seg of segments) {
      const isLast = seg === segments[segments.length - 1];
      if (clamped >= seg.start && (clamped < seg.end || (isLast && clamped <= seg.end))) {
        const span = seg.end - seg.start;
        return span > 0 ? seg.pxStart + ((clamped - seg.start) / span) * seg.pxSize : seg.pxStart;
      }
    }
    return width;
  };

  const invert = (pxValue: number): number => {
    if (segments.length === 0) return range.start;
    const clamped = Math.min(Math.max(pxValue, 0), width);
    for (const seg of segments) {
      const isLast = seg === segments[segments.length - 1];
      if (clamped >= seg.pxStart && (clamped < seg.pxStart + seg.pxSize || (isLast && clamped <= seg.pxStart + seg.pxSize))) {
        if (seg.pxSize <= 0) return seg.start;
        return seg.start + ((clamped - seg.pxStart) / seg.pxSize) * (seg.end - seg.start);
      }
    }
    return range.end;
  };

  const ticks = (target = 6): number[] => {
    if (visibleDuration <= 0) return [];
    const safeTarget = Math.max(1, target);
    const ideal = visibleDuration / safeTarget;
    const step = NICE_STEPS_MS.find((s) => s >= ideal) ?? NICE_STEPS_MS[NICE_STEPS_MS.length - 1];
    const out: number[] = [];
    for (const seg of segments) {
      if (seg.kind !== "time") continue;
      // Hour and day steps align to local time, not UTC: in a
      // non-whole-hour zone the local hour starts off the UTC hour.
      const off = step >= 3_600_000 ? -new Date(seg.start).getTimezoneOffset() * 60_000 : 0;
      const first = Math.ceil((seg.start + off) / step) * step - off;
      for (let t = first; t <= seg.end; t += step) {
        if (t >= range.start && t <= range.end && out[out.length - 1] !== t) out.push(t);
      }
    }
    return out;
  };

  return { range, width, gaps, x, invert, ticks };
}

export function formatTick(t: number, stepMs: number): string {
  const d = new Date(t);
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  const ss = String(d.getSeconds()).padStart(2, "0");
  if (stepMs >= 86_400_000) return `${d.getDate()} ${MONTHS[d.getMonth()]} ${hh}:${mm}`;
  if (stepMs >= 60_000) return `${hh}:${mm}`;
  return `${hh}:${mm}:${ss}`;
}
