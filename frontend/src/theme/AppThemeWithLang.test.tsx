import { describe, expect, it } from "vitest";
import { act, render, screen, waitFor } from "@testing-library/react";
import { useTheme } from "@mui/material/styles";

import i18n from "../i18n";
import { stubReducedMotion } from "../test/reducedMotion";
import AppThemeWithLang from "./AppThemeWithLang";
import { THEME_STORAGE_KEY, useThemeChoice } from "./themeChoice";

/** What the provider hands down: the direction, a locale string, the theme's shape, the motion. */
function Probe() {
  const theme = useTheme();
  const { themeId, setThemeId } = useThemeChoice();
  return (
    <>
      <span data-testid="direction">{theme.direction}</span>
      <span data-testid="locale">{theme.components?.MuiTablePagination?.defaultProps?.labelRowsPerPage ?? "none"}</span>
      <span data-testid="theme">{themeId}</span>
      <span data-testid="transition">{theme.transitions.create("opacity")}</span>
      <button type="button" onClick={() => setThemeId("console")}>console</button>
      <button type="button" onClick={() => setThemeId("brown")}>unknown</button>
    </>
  );
}

const renderThemed = () => render(<AppThemeWithLang><Probe /></AppThemeWithLang>);

describe("direction and locale, derived from the language", () => {
  it("are ltr and MUI's English for English", () => {
    renderThemed();
    expect(screen.getByTestId("direction")).toHaveTextContent("ltr");
    // `enUS` is empty — English is MUI's own default.
    expect(screen.getByTestId("locale")).toHaveTextContent("none");
  });

  it("are rtl and MUI's Hebrew for Hebrew", async () => {
    await i18n.changeLanguage("he");
    renderThemed();
    expect(screen.getByTestId("direction")).toHaveTextContent("rtl");
    expect(screen.getByTestId("locale")).toHaveTextContent("שורות בעמוד:");
  });

  it("follow a language change without a remount, together", async () => {
    renderThemed();
    await act(() => i18n.changeLanguage("he"));
    await waitFor(() => expect(screen.getByTestId("direction")).toHaveTextContent("rtl"));
    expect(screen.getByTestId("locale")).toHaveTextContent("שורות בעמוד:");
  });

  it("set dir and lang on the document", async () => {
    renderThemed();
    expect(document.documentElement).toHaveAttribute("dir", "ltr");
    expect(document.documentElement).toHaveAttribute("lang", "en");
    await act(() => i18n.changeLanguage("he"));
    await waitFor(() => expect(document.documentElement).toHaveAttribute("dir", "rtl"));
    expect(document.documentElement).toHaveAttribute("lang", "he");
    expect(document.body).toHaveAttribute("dir", "rtl");
  });
});

describe("the theme choice", () => {
  it("starts on the default theme", () => {
    renderThemed();
    expect(screen.getByTestId("theme")).toHaveTextContent("default");
  });

  it("starts on a stored theme", () => {
    localStorage.setItem(THEME_STORAGE_KEY, "high-contrast");
    renderThemed();
    expect(screen.getByTestId("theme")).toHaveTextContent("high-contrast");
  });

  it("ignores a stored id that names no theme", () => {
    localStorage.setItem(THEME_STORAGE_KEY, "brown");
    renderThemed();
    expect(screen.getByTestId("theme")).toHaveTextContent("default");
  });

  it("switches at once and keeps the choice", () => {
    renderThemed();
    act(() => screen.getByRole("button", { name: "console" }).click());
    expect(screen.getByTestId("theme")).toHaveTextContent("console");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("console");
  });

  it("ignores an unknown id", () => {
    renderThemed();
    act(() => screen.getByRole("button", { name: "unknown" }).click());
    expect(screen.getByTestId("theme")).toHaveTextContent("default");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBeNull();
  });
});

describe("reduced motion", () => {
  it("leaves MUI's transitions alone by default", () => {
    renderThemed();
    expect(screen.getByTestId("transition")).not.toHaveTextContent("none");
  });

  it("turns every transition off when the system asks for less motion", () => {
    stubReducedMotion();
    renderThemed();
    expect(screen.getByTestId("transition")).toHaveTextContent("none");
  });
});
