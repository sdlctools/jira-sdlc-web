import { describe, expect, it } from "vitest";

/*
  The tests' time zone is `vite.config.ts`'s (`test.env`), never the PC's or the shell's: run them with
  `TZ=Asia/Jerusalem yarn test:run` and they see UTC all the same.
*/
describe("the tests' time zone", () => {
  it("is UTC, in winter and in summer, for dates and for what is shown of them", () => {
    expect(process.env.TZ).toBe("UTC");
    expect(Intl.DateTimeFormat().resolvedOptions().timeZone).toBe("UTC");
    for (const month of [0, 6]) {
      const noon = new Date(Date.UTC(2026, month, 15, 12));
      expect(noon.getTimezoneOffset()).toBe(0);
      expect(noon.toLocaleTimeString("en-GB")).toBe("12:00:00");
    }
  });
});
