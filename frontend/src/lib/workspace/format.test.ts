import { describe, expect, it } from "vitest";

import { compactNumber, dayOf, duration, shortDate, signedPercent } from "./format";

describe("format", () => {
  it("compacts large counts", () => {
    expect(compactNumber(10_400_509_539, "en")).toBe("10.4B");
    expect(compactNumber(996, "en")).toBe("996");
    // Hebrew's own ends in a right-to-left mark, which turns "64.5K / 1M" around (backlog 946).
    expect(compactNumber(64_500, "he")).toBe("64.5K");
    expect(compactNumber(64_500, "en", 0)).toBe("65K");
  });

  it("signs a change", () => {
    expect(signedPercent(84.6)).toBe("+85%");
    expect(signedPercent(-14.9)).toBe("-15%");
    expect(signedPercent(0)).toBe("0%");
  });

  it("keeps a timestamp's own day", () => {
    expect(dayOf("2026-11-01T23:30:00-05:00")).toBe("2026-11-01");
    expect(shortDate("2026-11-01T23:30:00-05:00", "en")).toBe("Nov 1, 2026");
    expect(shortDate("garbage", "en")).toBe("garbage");
  });

  it("reads a duration", () => {
    expect(duration(40)).toBe("40 s");
    expect(duration(720)).toBe("12 m");
    expect(duration(3_900)).toBe("1 h 05 m");
  });
});
