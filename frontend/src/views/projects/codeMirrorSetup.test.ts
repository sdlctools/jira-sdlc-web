import { describe, expect, it } from "vitest";
import { Text } from "@codemirror/state";
import { Chunk } from "@codemirror/merge";

import { lineMarks } from "./codeMirrorSetup";

const doc = (s: string) => Text.of(s.split("\n"));
const marksOf = (base: string, text: string) => {
  const b = doc(text);
  return Object.fromEntries(lineMarks(Chunk.build(doc(base), b), b));
};

describe("lineMarks (JSW-34): each line's mark against git's base", () => {
  it("marks nothing when the text is the base", () => {
    expect(marksOf("a\nb\nc\n", "a\nb\nc\n")).toEqual({});
  });
  it("marks a changed line, and added lines", () => {
    expect(marksOf("a\nb\nc\n", "a\nB\nc\n")).toEqual({ 2: "changed" });
    expect(marksOf("a\nc\n", "a\nb1\nb2\nc\n")).toEqual({ 2: "added", 3: "added" });
  });
  it("marks the line after removed ones, or the last when they ended the file", () => {
    expect(marksOf("a\nb\nc\n", "a\nc\n")).toEqual({ 2: "removed" });
    expect(marksOf("a\nb\nc\n", "a\nb\n")).toEqual({ 3: "removed" });
  });
  it("marks a conflict hunk's lines in a result against its base", () => {
    const result = "one\n<<<<<<< HEAD\nours\n=======\ntheirs\n>>>>>>> t\nend\n";
    expect(marksOf("one\nshared\nend\n", result)).toEqual({ 2: "changed", 3: "changed", 4: "changed", 5: "changed", 6: "changed" });
  });
});
