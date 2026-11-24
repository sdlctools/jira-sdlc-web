import { describe, expect, it } from "vitest";

import { DEFAULT_THEME_ID, isThemeId, themeById, themes } from "./registry";

describe("the theme registry", () => {
  it("ships default, high contrast and console, the default first", () => {
    expect(themes.map((theme) => theme.id)).toEqual(["default", "high-contrast", "console"]);
    expect(DEFAULT_THEME_ID).toBe("default");
  });

  it("gives every theme a unique id and its own catalog key", () => {
    expect(new Set(themes.map((theme) => theme.id)).size).toBe(themes.length);
    for (const theme of themes) expect(theme.labelKey).toBe(`settings.appearance.themes.${theme.id}`);
  });

  it("sets both accessibility colours in both schemes of every theme", () => {
    for (const theme of themes) {
      for (const scheme of [theme.light, theme.dark]) {
        expect(scheme.focusRing, theme.id).toMatch(/^#|^rgb/);
        expect(scheme.controlBorder, theme.id).toMatch(/^#|^rgb/);
      }
    }
  });

  it("tells a registered id from anything else", () => {
    expect(isThemeId("console")).toBe(true);
    expect(isThemeId("brown")).toBe(false);
    expect(isThemeId(null)).toBe(false);
    expect(isThemeId(3)).toBe(false);
  });

  it("falls back to the default for an unknown, empty or missing id", () => {
    expect(themeById("high-contrast").id).toBe("high-contrast");
    for (const id of ["brown", "", null, undefined]) expect(themeById(id).id).toBe(DEFAULT_THEME_ID);
  });
});
