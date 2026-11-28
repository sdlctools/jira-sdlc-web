import { describe, expect, it } from "vitest";

import { DEFAULT_LIMITS, followupBadge, freshNote, warmLeftMs, windowShare } from "./followup";

const at = (warm: boolean, context: number) => ({ warm, context, depends: false, length: null, limits: DEFAULT_LIMITS });

describe("the resume / fresh badge", () => {
  it("is measured by default: warm and up to 200K resumes, else fresh with the hint", () => {
    expect(followupBadge(at(true, 190_000))).toEqual({ choice: "resume", reason: "warmSmall", hint: false });
    expect(followupBadge(at(true, 200_000)).choice).toBe("resume");
    expect(followupBadge(at(true, 250_000))).toEqual({ choice: "fresh", reason: "large", hint: true });
    expect(followupBadge(at(false, 50_000))).toEqual({ choice: "fresh", reason: "cold", hint: true });
  });

  it("resumes, warm or cold, when the fix depends on what the session knows", () => {
    expect(followupBadge({ ...at(false, 350_000), depends: true })).toEqual({ choice: "resume", reason: "depends", hint: false });
    expect(followupBadge({ ...at(true, 350_000), depends: true, length: "long" }).choice).toBe("resume");
  });

  it("follows §7 with a length: short fits 200K, long only 100K, cold is fresh", () => {
    expect(followupBadge({ ...at(true, 190_000), length: "short" }).choice).toBe("resume");
    expect(followupBadge({ ...at(true, 190_000), length: "long" })).toEqual({ choice: "fresh", reason: "tooLarge", hint: true });
    expect(followupBadge({ ...at(true, 90_000), length: "long" })).toEqual({ choice: "resume", reason: "warmFits", hint: false });
    expect(followupBadge({ ...at(true, 250_000), length: "short" }).choice).toBe("fresh");
    expect(followupBadge({ ...at(false, 90_000), length: "short" }).reason).toBe("cold");
  });

  it("follows the limits staff set: a 450K session resumes under a 500K limit", () => {
    const limits = { short: 500_000, long: 250_000 };
    expect(followupBadge({ ...at(true, 450_000), limits }).choice).toBe("resume");
    expect(followupBadge({ ...at(true, 450_000), limits, length: "long" }).choice).toBe("fresh");
    expect(followupBadge({ ...at(true, 240_000), limits, length: "long" }).choice).toBe("resume");
    expect(followupBadge(at(true, 450_000)).choice).toBe("fresh"); // today's 200K
  });
});

describe("the follow-up's arithmetic", () => {
  it("counts the cache down to its hour, then reads cold", () => {
    const now = Date.parse("2026-11-28T11:00:00Z");
    expect(warmLeftMs("2026-11-28T11:37:00Z", now)).toBe(37 * 60_000);
    expect(warmLeftMs("2026-11-28T10:59:00Z", now)).toBe(0);
    expect(warmLeftMs(null, now)).toBe(0);
  });

  it("shows a share of the window only with K", () => {
    expect(windowShare(1.6, 0.1)).toBeCloseTo(16);
    expect(windowShare(1.6, null)).toBeNull();
  });

  it("quotes the findings in a fresh run's note", () => {
    expect(freshNote(128, "Rename the flag.\nKeep the API.")).toBe(
      "A follow-up to run 128, started fresh. The findings:\n\n> Rename the flag.\n> Keep the API.");
    expect(freshNote(1, "x".repeat(5000)).length).toBe(2000);
  });
});
