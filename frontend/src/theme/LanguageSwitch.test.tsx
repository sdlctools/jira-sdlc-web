import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import i18n, { LANGUAGE_STORAGE_KEY } from "../i18n";
import { useUnsavedWorkGuard } from "../views/main/unsavedWork";
import AppThemeWithLang from "./AppThemeWithLang";
import LanguageSwitch from "./LanguageSwitch";

/** A screen holding unsaved work while it is mounted. */
function DirtyScreen() {
  useUnsavedWorkGuard(true);
  return null;
}

const renderSwitch = ({ dirty = false, compact = false } = {}) =>
  render(
    <AppThemeWithLang>
      <LanguageSwitch compact={compact} />
      {dirty && <DirtyScreen />}
    </AppThemeWithLang>,
  );

const choose = async (option: string) => {
  const user = userEvent.setup();
  await user.click(screen.getByRole("combobox", { name: "Switch language" }));
  await user.click(screen.getByRole("option", { name: option }));
  return user;
};

describe("LanguageSwitch", () => {
  it("names the current language, or its code when compact", () => {
    const { unmount } = renderSwitch();
    expect(screen.getByRole("combobox", { name: "Switch language" })).toHaveTextContent("English");
    unmount();
    renderSwitch({ compact: true });
    expect(screen.getByRole("combobox", { name: "Switch language" })).toHaveTextContent("EN");
  });

  it("switches the language, moves the address under its prefix and keeps the choice", async () => {
    window.history.replaceState(null, "", "/items/new?x=1#top");
    renderSwitch();
    await choose("Hebrew");
    expect(i18n.language).toBe("he");
    expect(window.location.pathname).toBe("/he/items/new");
    expect(window.location.search).toBe("?x=1");
    expect(window.location.hash).toBe("#top");
    expect(localStorage.getItem(LANGUAGE_STORAGE_KEY)).toBe("he");
  });

  it("moves back to the unprefixed address for English", async () => {
    await i18n.changeLanguage("he");
    window.history.replaceState(null, "", "/he/about");
    renderSwitch();
    const user = userEvent.setup();
    await user.click(screen.getByRole("combobox", { name: "החלפת שפה" }));
    await user.click(screen.getByRole("option", { name: "אנגלית" }));
    expect(i18n.language).toBe("en");
    expect(window.location.pathname).toBe("/about");
  });

  it("asks first while a screen holds unsaved work, and staying changes nothing", async () => {
    window.history.replaceState(null, "", "/items");
    renderSwitch({ dirty: true });
    const user = await choose("Hebrew");
    expect(await screen.findByRole("dialog", { name: "Switch language?" })).toBeInTheDocument();
    expect(i18n.language).toBe("en");
    await user.click(screen.getByRole("button", { name: "Stay" }));
    expect(i18n.language).toBe("en");
    expect(window.location.pathname).toBe("/items");
    expect(localStorage.getItem(LANGUAGE_STORAGE_KEY)).toBeNull();
  });

  it("switches once the reader confirms", async () => {
    window.history.replaceState(null, "", "/items");
    renderSwitch({ dirty: true });
    const user = await choose("Hebrew");
    await user.click(await screen.findByRole("button", { name: "Switch" }));
    expect(i18n.language).toBe("he");
    expect(window.location.pathname).toBe("/he/items");
  });
});
