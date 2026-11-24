import { describe, expect, it } from "vitest";

import { createTimeScale, findIdleGaps, formatTick } from "./timeScale";

const RANGE = { start: 0, end: 100_000 };

describe("findIdleGaps", () => {
  it("merges overlapping and touching intervals", () => {
    const gaps = findIdleGaps(
      [
        { start: 0, end: 10_000 },
        { start: 5_000, end: 20_000 },
        { start: 20_000, end: 30_000 },
        { start: 90_000, end: 100_000 },
      ],
      RANGE,
      5_000,
    );
    expect(gaps).toEqual([{ start: 30_000, end: 90_000 }]);
  });
  it("finds gaps at the start and end of the range", () => {
    expect(findIdleGaps([{ start: 40_000, end: 60_000 }], RANGE, 5_000)).toEqual([
      { start: 0, end: 40_000 },
      { start: 60_000, end: 100_000 },
    ]);
  });
  it("returns no gaps when always busy or gaps are too small", () => {
    expect(findIdleGaps([{ start: 0, end: 100_000 }], RANGE, 5_000)).toEqual([]);
    expect(findIdleGaps([{ start: 0, end: 50_000 }, { start: 53_000, end: 100_000 }], RANGE, 5_000)).toEqual([]);
    expect(findIdleGaps([], RANGE, 5_000)).toEqual([{ start: 0, end: 100_000 }]);
  });
  it("clips intervals to the range and sorts them", () => {
    expect(
      findIdleGaps(
        [
          { start: 80_000, end: 200_000 },
          { start: -50_000, end: 10_000 },
        ],
        RANGE,
        1_000,
      ),
    ).toEqual([{ start: 10_000, end: 80_000 }]);
  });
});

describe("createTimeScale", () => {
  it("maps linearly without gaps and round-trips", () => {
    const s = createTimeScale({ range: RANGE, width: 500 });
    expect(s.x(0)).toBe(0);
    expect(s.x(50_000)).toBe(250);
    expect(s.x(100_000)).toBe(500);
    for (const t of [0, 12_345, 50_000, 99_999, 100_000]) expect(Math.round(s.invert(s.x(t)))).toBe(t);
  });
  it("gives a gap exactly gapWidth and compresses the rest", () => {
    const gap = { start: 40_000, end: 80_000 };
    const s = createTimeScale({ range: RANGE, width: 528, gaps: [gap], gapWidth: 28 });
    expect(s.x(40_000)).toBeCloseTo((40_000 / 60_000) * 500);
    expect(s.x(80_000) - s.x(40_000)).toBeCloseTo(28);
    // Inside a gap: proportional share of gapWidth.
    expect(s.x(60_000)).toBeCloseTo(s.x(40_000) + 14);
    for (const t of [0, 20_000, 40_000, 60_000, 80_000, 100_000]) expect(Math.round(s.invert(s.x(t)))).toBe(t);
    for (const px of [0, 100, 350, 500, 528]) expect(s.x(s.invert(px))).toBeCloseTo(px);
  });
  it("keeps ticks out of gaps", () => {
    const gap = { start: 40_000, end: 80_000 };
    const s = createTimeScale({ range: RANGE, width: 528, gaps: [gap], gapWidth: 28 });
    const ticks = s.ticks(6);
    expect(ticks.length).toBeGreaterThan(0);
    for (const t of ticks) expect(t <= gap.start || t >= gap.end).toBe(true);
  });
  it("aligns hour ticks to local time in a non-whole-hour zone", () => {
    const previous = process.env.TZ;
    process.env.TZ = "Asia/Kolkata";
    try {
      const start = Date.UTC(2026, 0, 1, 0, 0, 0);
      const s = createTimeScale({ range: { start, end: start + 6 * 3_600_000 }, width: 600 });
      const ticks = s.ticks(6);
      expect(ticks.length).toBeGreaterThan(1);
      for (const t of ticks) {
        const local = new Date(t);
        expect(local.getMinutes()).toBe(0);
        expect(local.getSeconds()).toBe(0);
      }
    } finally {
      if (previous === undefined) delete process.env.TZ;
      else process.env.TZ = previous;
    }
  });
  it("chooses nice steps from seconds to days", () => {
    const sec = createTimeScale({ range: { start: 0, end: 30_000 }, width: 600 });
    const secTicks = sec.ticks(6);
    expect(secTicks[1] - secTicks[0]).toBe(5_000);
    const day = createTimeScale({ range: { start: 0, end: 7 * 86_400_000 }, width: 600 });
    const dayTicks = day.ticks(6);
    expect(dayTicks.length).toBeGreaterThan(1);
    expect(dayTicks[1] - dayTicks[0]).toBeGreaterThanOrEqual(86_400_000 / 2);
    for (let i = 1; i < dayTicks.length; i += 1) expect(dayTicks[i]).toBeGreaterThan(dayTicks[i - 1]);
  });
});

describe("formatTick", () => {
  it("formats by step in local 24h time", () => {
    const t = new Date(2026, 10, 18, 9, 5, 7).getTime();
    expect(formatTick(t, 5_000)).toBe("09:05:07");
    expect(formatTick(t, 300_000)).toBe("09:05");
    expect(formatTick(t, 86_400_000)).toBe("18 Nov 09:05");
  });
});
