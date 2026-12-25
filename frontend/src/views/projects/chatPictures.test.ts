import { afterEach, describe, expect, it, vi } from "vitest";

import { sayToPlayground } from "../../api/workspace";
import { pastedPictures, PICTURE_MAX_MB, sortPicked } from "./chatPictures";

const file = (name: string, type: string, size = 3) => {
  const made = new File(["abc"], name, { type });
  Object.defineProperty(made, "size", { value: size });
  return made;
};
const clipboard = (text: string, files: File[]) => ({ getData: () => text, files }) as unknown as DataTransfer;

describe("a chat's pictures", () => {
  it("takes images up to the limits, and says why each other one can't join", () => {
    const [a, b, c] = [file("a.png", "image/png"), file("b.webp", "image/webp"), file("c.gif", "image/gif")];
    expect(sortPicked([a, file("d.svg", "image/svg+xml"), file("big.png", "image/png", PICTURE_MAX_MB * 1024 * 1024 + 1), b, c], 3)).toEqual({
      taken: [a, b],
      refused: [{ why: "notImage", name: "d.svg" }, { why: "tooLarge", name: "big.png" }, { why: "tooMany", name: "c.gif" }],
    });
    const untyped = file("shot", "");  // the server reads its bytes
    expect(sortPicked([untyped], 0).taken).toEqual([untyped]);
  });

  it("leaves a paste with text a text paste", () => {
    const shot = file("image.png", "image/png");
    expect(pastedPictures(clipboard("", [shot, file("a.pdf", "application/pdf")]))).toEqual([shot]);
    expect(pastedPictures(clipboard("A1\tB1", [shot]))).toEqual([]);
    expect(pastedPictures(clipboard("just words", []))).toEqual([]);
  });
});

describe("sending them", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("goes as one form with the message, and as JSON without pictures", async () => {
    const fetch = vi.fn(async (_url: string, _init: RequestInit) => new Response("{}", { status: 201 }));
    vi.stubGlobal("fetch", fetch);
    const sent = (n: number) => fetch.mock.calls.filter(([url]) => url.endsWith("/chat/"))[n][1];  // not the CSRF token's read
    const shot = file("a.png", "image/png");
    await sayToPlayground(5, "See this.", { fresh: true, images: [shot, shot] });
    const form = sent(0).body as FormData;
    expect([form.get("message"), form.get("fresh"), form.has("chat"), form.getAll("images").length]).toEqual(["See this.", "true", false, 2]);
    expect(new Headers(sent(0).headers).has("Content-Type")).toBe(false);  // the browser's, with the boundary
    await sayToPlayground(5, "Words.", { chat: 60, profile: 2 });
    expect(sent(1).body).toBe('{"message":"Words.","chat":60,"profile":2}');
    await sayToPlayground(5, "Again.", { chat: 60, profile: 2, images: [shot] });
    const again = sent(2).body as FormData;
    expect([again.get("chat"), again.get("profile"), again.has("fresh")]).toEqual(["60", "2", false]);
  });
});
