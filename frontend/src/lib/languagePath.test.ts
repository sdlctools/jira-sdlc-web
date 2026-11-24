import { describe, expect, it } from "vitest";

import {
  appPathOf,
  languagePrefixOf,
  localizedAppPath,
  prefixedLanguages,
  routerBasename,
  switchedLanguageUrl,
  unprefixedAppPath,
} from "./languagePath";

describe("prefixedLanguages", () => {
  it("is every language but the default", () => {
    expect(prefixedLanguages).toEqual(["he"]);
  });
});

describe("appPathOf", () => {
  it("is the pathname itself under the root base", () => {
    expect(appPathOf("/he/items", "/")).toBe("/he/items");
    expect(appPathOf("/", "/")).toBe("/");
  });

  it("strips a sub-path base, with or without its trailing slash", () => {
    expect(appPathOf("/studio/he/items", "/studio/")).toBe("/he/items");
    expect(appPathOf("/studio", "/studio/")).toBe("/");
    expect(appPathOf("/studio/x", "/studio")).toBe("/x");
  });

  it("treats a pathname outside the base as the base", () => {
    expect(appPathOf("/elsewhere", "/studio/")).toBe("/");
  });
});

describe("languagePrefixOf", () => {
  it("reads a shipped language's prefix", () => {
    expect(languagePrefixOf("/he/items")).toBe("he");
    expect(languagePrefixOf("/he")).toBe("he");
  });

  it("is undefined for the default language, an unknown one, or a word that only starts like one", () => {
    expect(languagePrefixOf("/en/items")).toBeUndefined();
    expect(languagePrefixOf("/fr/items")).toBeUndefined();
    expect(languagePrefixOf("/hello")).toBeUndefined();
    expect(languagePrefixOf("/")).toBeUndefined();
  });
});

describe("unprefixedAppPath and localizedAppPath", () => {
  it("strip and add the prefix", () => {
    expect(unprefixedAppPath("/he/items")).toBe("/items");
    expect(unprefixedAppPath("/he")).toBe("/");
    expect(unprefixedAppPath("/items")).toBe("/items");
    expect(localizedAppPath("/items", "he")).toBe("/he/items");
    expect(localizedAppPath("/", "he")).toBe("/he/");
    expect(localizedAppPath("/items", "en")).toBe("/items");
  });
});

describe("routerBasename", () => {
  it("is the base for the default language and the base plus the prefix for another", () => {
    expect(routerBasename("/", "en")).toBe("/");
    expect(routerBasename("/", "he")).toBe("/he");
    expect(routerBasename("/studio/", "he")).toBe("/studio/he");
    expect(routerBasename("/studio", "he")).toBe("/studio/he");
  });
});

describe("switchedLanguageUrl", () => {
  const at = (pathname: string, search = "", hash = "") => ({ pathname, search, hash });

  it("moves the same page under the other language, query and hash kept", () => {
    expect(switchedLanguageUrl(at("/items/new", "?a=1", "#x"), "/", "he")).toBe("/he/items/new?a=1#x");
    expect(switchedLanguageUrl(at("/he/items/new", "?a=1", "#x"), "/", "en")).toBe("/items/new?a=1#x");
  });

  it("handles the front page and a sub-path base", () => {
    expect(switchedLanguageUrl(at("/"), "/", "he")).toBe("/he/");
    expect(switchedLanguageUrl(at("/he"), "/", "en")).toBe("/");
    expect(switchedLanguageUrl(at("/studio/about"), "/studio/", "he")).toBe("/studio/he/about");
  });

  it("is the same address when the language does not change", () => {
    expect(switchedLanguageUrl(at("/he/about"), "/", "he")).toBe("/he/about");
  });
});
