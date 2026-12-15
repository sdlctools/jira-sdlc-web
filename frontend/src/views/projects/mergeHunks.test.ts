import { describe, expect, it } from "vitest";

import { hunkAt, hunkTaken, parseHunks, stepHunk, takeHunk } from "./mergeHunks";

const TWO = [
  "one",
  "<<<<<<< HEAD",
  "ours line",
  "=======",
  "theirs line",
  ">>>>>>> origin/development",
  "middle",
  "<<<<<<< HEAD",
  "a",
  "||||||| base",
  "b",
  "=======",
  "c",
  "d",
  ">>>>>>> origin/development",
  "end",
  "",
].join("\n");

describe("parseHunks", () => {
  it("reads git's hunks, with a base part only in the diff3 style", () => {
    const [first, second] = parseHunks(TWO);
    expect(first).toMatchObject({ line: 2, ours: "ours line\n", base: null, theirs: "theirs line\n" });
    expect(second).toMatchObject({ line: 8, ours: "a\n", base: "b\n", theirs: "c\nd\n" });
    expect(TWO.slice(first.start, first.end)).toBe("<<<<<<< HEAD\nours line\n=======\ntheirs line\n>>>>>>> origin/development\n");
  });

  it("is no hunk: markers without partners, or not at a line's start", () => {
    expect(parseHunks("<<<<<<< HEAD\nonly\n")).toEqual([]);
    expect(parseHunks("x <<<<<<< HEAD\na\n=======\nb\n>>>>>>> t\n")).toEqual([]);
    expect(parseHunks("a\n=======\nb\n")).toEqual([]); // a heading's underline is content
    expect(parseHunks("")).toEqual([]);
  });

  it("reads a last hunk with no newline at the end of the file", () => {
    const [h] = parseHunks("<<<<<<< HEAD\na\n=======\nb\n>>>>>>> t");
    expect(h).toMatchObject({ ours: "a\n", theirs: "b\n" });
  });
});

describe("takeHunk", () => {
  it("replaces only the hunk: ours, theirs, or both (ours first)", () => {
    const [first] = parseHunks(TWO);
    expect(takeHunk(TWO, first, "ours").split("\n").slice(0, 3)).toEqual(["one", "ours line", "middle"]);
    expect(takeHunk(TWO, first, "theirs").split("\n").slice(0, 3)).toEqual(["one", "theirs line", "middle"]);
    expect(takeHunk(TWO, first, "both").split("\n").slice(0, 4)).toEqual(["one", "ours line", "theirs line", "middle"]);
    const rest = takeHunk(TWO, first, "ours");
    expect(parseHunks(rest)).toHaveLength(1); // the other one is still there, at its new place
  });

  it("takes both when ours has no last newline", () => {
    const text = "<<<<<<< HEAD\n=======\nb\n>>>>>>> t\n";
    const [h] = parseHunks(text);
    expect(takeHunk(text, h, "both")).toBe("b\n");
  });
});

describe("hunkAt and stepHunk", () => {
  it("finds the hunk at the caret, and steps either way, wrapping", () => {
    const hunks = parseHunks(TWO);
    const [first, second] = hunks;
    expect(hunkAt(hunks, 0)).toBe(first);
    expect(hunkAt(hunks, first.start + 3)).toBe(first);
    expect(hunkAt(hunks, first.end + 1)).toBe(second);
    expect(hunkAt(hunks, TWO.length)).toBe(first);
    expect(stepHunk(hunks, 0, 1)).toBe(first);
    expect(stepHunk(hunks, first.start, 1)).toBe(second);
    expect(stepHunk(hunks, second.start, 1)).toBe(first);
    expect(stepHunk(hunks, second.start + 2, -1)).toBe(first);
    expect(stepHunk(hunks, first.start, -1)).toBe(second);
    expect(stepHunk(hunks, TWO.length, -1)).toBe(second);
    expect(stepHunk([], 0, 1)).toBeUndefined();
  });

  it("gives what a hunk becomes, which takeHunk puts in its place", () => {
    const [first, second] = parseHunks(TWO);
    expect(hunkTaken(first, "ours")).toBe("ours line\n");
    expect(hunkTaken(first, "theirs")).toBe("theirs line\n");
    expect(hunkTaken(first, "both")).toBe("ours line\ntheirs line\n");
    expect(hunkTaken(second, "theirs")).toBe("c\nd\n");
    expect(takeHunk(TWO, first, "both")).toBe(TWO.slice(0, first.start) + "ours line\ntheirs line\n" + TWO.slice(first.end));
  });
});
