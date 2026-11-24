import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import Box from "@mui/material/Box";
import { useTheme } from "@mui/material/styles";

import i18n from "../../i18n";
import AppThemeWithLang from "../../theme/AppThemeWithLang";
import { ForceLTR } from "./ForceLTR";

const Probe = ({ testId }: { testId: string }) => {
  const theme = useTheme();
  return <Box data-testid={testId} data-direction={theme.direction} sx={{ marginInlineStart: 1 }} />;
};

describe("ForceLTR", () => {
  it("keeps its subtree left to right under Hebrew: the theme's direction, the cache and dir", async () => {
    await i18n.changeLanguage("he");
    render(
      <AppThemeWithLang>
        <Probe testId="outside" />
        <ForceLTR testId="forced"><Probe testId="inside" /></ForceLTR>
      </AppThemeWithLang>,
    );
    expect(screen.getByTestId("outside")).toHaveAttribute("data-direction", "rtl");
    expect(screen.getByTestId("outside").className).toMatch(/\bmuirtl-/);
    expect(screen.getByTestId("inside")).toHaveAttribute("data-direction", "ltr");
    expect(screen.getByTestId("inside").className).toMatch(/\bmuiltr-/);
    expect(screen.getByTestId("forced")).toHaveAttribute("dir", "ltr");
  });

  it("keeps the outer theme's colour variables", async () => {
    await i18n.changeLanguage("he");
    let outerVars: unknown;
    let innerVars: unknown;
    const Read = ({ into }: { into: (vars: unknown) => void }) => { into(useTheme().vars); return null; };
    render(
      <AppThemeWithLang>
        <Read into={(v) => { outerVars = v; }} />
        <ForceLTR><Read into={(v) => { innerVars = v; }} /></ForceLTR>
      </AppThemeWithLang>,
    );
    expect(innerVars).toBeDefined();
    expect(innerVars).toBe(outerVars);
  });

  it("changes nothing under English", () => {
    render(
      <AppThemeWithLang>
        <ForceLTR><Probe testId="inside" /></ForceLTR>
      </AppThemeWithLang>,
    );
    expect(screen.getByTestId("inside")).toHaveAttribute("data-direction", "ltr");
    expect(screen.getByTestId("inside").className).toMatch(/\bmuiltr-/);
  });
});
