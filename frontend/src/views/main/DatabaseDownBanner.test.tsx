import { describe, expect, it } from "vitest";
import { act, screen } from "@testing-library/react";

import { databaseIsDown, resetDatabaseDown } from "../../api/databaseDown";
import i18n from "../../i18n";
import { expectNoAxeViolations } from "../../test/axe";
import { renderApp } from "../../test/renderApp";

describe("DatabaseDownBanner", () => {
  it("says it above the screen, with what to do, and goes when it is back", async () => {
    renderApp("/about");
    expect(screen.queryByTestId("layout-database-down")).toBeNull();
    act(() => databaseIsDown({ start: "cd /app && ./stack start" }, async () => false));
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("The app's database is down");
    expect(screen.getByTestId("layout-database-down-detail")).toHaveTextContent("cd /app && ./stack start");
    expect(screen.getByTestId("layout-database-down-detail")).toHaveAttribute("dir", "ltr");
    expect(screen.getByRole("heading", { level: 1, name: "About" })).toBeInTheDocument(); // the screen stays
    await expectNoAxeViolations(alert);
    act(() => resetDatabaseDown());
    expect(screen.queryByTestId("layout-database-down")).toBeNull();
  });

  it("says it in the playground panel too, which has no shell", () => {
    renderApp("/projects/app/playgrounds/5/chat");
    act(() => databaseIsDown({ start: "" }, async () => false));
    expect(screen.getByRole("alert")).toHaveTextContent("The app's database is down");
  });

  it("names no command it wasn't told, in Hebrew too", async () => {
    await i18n.changeLanguage("he");
    renderApp("/about");
    act(() => databaseIsDown({ start: "" }, async () => false));
    expect(screen.getByRole("alert")).toHaveTextContent("מסד הנתונים של האפליקציה אינו פועל");
    expect(screen.getByRole("alert")).not.toHaveTextContent("במחשב הזה");
  });
});
