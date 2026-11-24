import { describe, expect, it } from "vitest";

import {
  asAppLanguage,
  defaultLanguage,
  LANGUAGE_STORAGE_KEY,
  readStoredLanguage,
  rtlLanguages,
  storeLanguage,
  supportedLanguages,
} from "./i18n";

describe("asAppLanguage", () => {
  it("passes through a language this app ships", () => {
    expect(asAppLanguage("he")).toBe("he");
    expect(asAppLanguage("en")).toBe("en");
  });

  it("strips a region", () => {
    expect(asAppLanguage("he-IL")).toBe("he");
    expect(asAppLanguage("en-US")).toBe("en");
  });

  it("falls back to the default for anything else", () => {
    expect(asAppLanguage("fr")).toBe(defaultLanguage);
    expect(asAppLanguage("")).toBe(defaultLanguage);
    expect(asAppLanguage(undefined)).toBe(defaultLanguage);
  });
});

describe("language declarations", () => {
  it("declares a default that is shipped, and left to right", () => {
    expect(supportedLanguages).toContain(defaultLanguage);
    expect(rtlLanguages).not.toContain(defaultLanguage);
  });

  it("declares only shipped languages as right to left", () => {
    for (const language of rtlLanguages) expect(supportedLanguages).toContain(language);
  });
});

describe("the stored language", () => {
  it("is undefined until one is stored", () => {
    expect(readStoredLanguage()).toBeUndefined();
  });

  it("round-trips a shipped language", () => {
    storeLanguage("he");
    expect(localStorage.getItem(LANGUAGE_STORAGE_KEY)).toBe("he");
    expect(readStoredLanguage()).toBe("he");
  });

  it("ignores a stored language the app does not ship", () => {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, "fr");
    expect(readStoredLanguage()).toBeUndefined();
  });

  it("reads a stored tag with a region as its language", () => {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, "he-IL");
    expect(readStoredLanguage()).toBe("he");
  });
});
