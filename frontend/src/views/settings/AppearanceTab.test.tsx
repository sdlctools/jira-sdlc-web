import { describe, expect, it } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { THEME_STORAGE_KEY } from "../../theme/themeChoice";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";

describe("Settings → Appearance", () => {
  it("is where /settings and an unknown tab land", async () => {
    const { router } = renderApp("/settings");
    await waitFor(() => expect(router.state.location.pathname).toBe("/settings/appearance"));
    expect(screen.getByTestId("appearance-tab")).toBeInTheDocument();

    await router.navigate("/settings/nope");
    await waitFor(() => expect(router.state.location.pathname).toBe("/settings/appearance"));
  });

  it("lists every theme, the current one checked", () => {
    renderApp("/settings/appearance");
    const group = screen.getByRole("radiogroup");
    expect(group).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Default" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "High contrast" })).not.toBeChecked();
    expect(screen.getByRole("radio", { name: "Console" })).not.toBeChecked();
  });

  it("applies a theme at once and keeps it", async () => {
    const user = userEvent.setup();
    renderApp("/settings/appearance");
    await user.click(screen.getByRole("radio", { name: "Console" }));
    expect(screen.getByRole("radio", { name: "Console" })).toBeChecked();
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("console");
    // What the theme looks like (its font, its colours) is not checked here:
    // jsdom resolves no CSS variables. `contrast.test.ts` checks its colours;
    // a browser run is how to see the rest.
  });

  it("opens on the stored theme", () => {
    localStorage.setItem(THEME_STORAGE_KEY, "high-contrast");
    renderApp("/settings/appearance");
    expect(screen.getByRole("radio", { name: "High contrast" })).toBeChecked();
  });

  it("sets the colour mode, system included", async () => {
    const user = userEvent.setup();
    renderApp("/settings/appearance");
    const group = await screen.findByRole("group", { name: "Color mode" });
    await user.click(screen.getByRole("button", { name: "Dark" }));
    await waitFor(() => expect(document.documentElement).toHaveAttribute("data-mui-color-scheme", "dark"));
    expect(screen.getByRole("button", { name: "Dark" })).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "System" }));
    expect(screen.getByRole("button", { name: "System" })).toHaveAttribute("aria-pressed", "true");
    // jsdom's system (setup.ts) prefers light.
    await waitFor(() => expect(document.documentElement).toHaveAttribute("data-mui-color-scheme", "light"));
    expect(group).toBeInTheDocument();
  });

  it("has no WCAG A / AA violations", async () => {
    renderApp("/settings/appearance");
    await expectNoAxeViolations(screen.getByTestId("appearance-tab"));
  });
});
