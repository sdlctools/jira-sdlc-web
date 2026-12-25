import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiRequest, serverMessage } from "./client";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("serverMessage", () => {
  it("returns a detail string", () => {
    expect(serverMessage({ detail: "nope" }, "fallback")).toBe("nope");
  });

  it("joins field errors", () => {
    expect(serverMessage({ image: ["too big", "wrong type"], name: "required" }, "fallback")).toBe(
      "image: too big wrong type; name: required",
    );
  });

  it("falls back for non-objects and empty bodies", () => {
    expect(serverMessage(null, "fallback")).toBe("fallback");
    expect(serverMessage("oops", "fallback")).toBe("fallback");
    expect(serverMessage({}, "fallback")).toBe("fallback");
  });
});

describe("apiRequest", () => {
  it("requests /api/v1<path> same-origin and returns the JSON body", async () => {
    const fetchMock = vi.fn(async () => jsonResponse({ id: 7 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiRequest<{ id: number }>("/plans/7/")).resolves.toEqual({ id: 7 });
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/plans/7/", { credentials: "same-origin", headers: expect.any(Headers) });
  });

  it("passes the caller's init through", async () => {
    const fetchMock = vi.fn(async () => jsonResponse({ ok: true }));
    vi.stubGlobal("fetch", fetchMock);

    await apiRequest("/plans/", { method: "POST", body: "{}" });
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/plans/", {
      credentials: "same-origin",
      method: "POST",
      body: "{}",
      headers: expect.any(Headers),
    });
  });

  it("resolves undefined for 204", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 204 })));
    await expect(apiRequest("/plans/7/")).resolves.toBeUndefined();
  });

  it("rejects with ApiError on 404, keeping status, body and the server's message", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({ error: "not found" }, 404)));

    const error = await apiRequest("/plans/999/").catch((cause: unknown) => cause);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 404, body: { error: "not found" } });
    expect((error as ApiError).message).toContain("not found");
  });

  it("rejects with ApiError on 500 with a detail message", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({ detail: "boom" }, 500)));

    const error = await apiRequest("/plans/").catch((cause: unknown) => cause);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 500, message: "boom" });
  });

  it("rejects with ApiError status 0 on a network failure", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new Error("offline");
      }),
    );

    const error = await apiRequest("/plans/").catch((cause: unknown) => cause);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 0, message: "offline" });
  });
});

describe("apiRequest CSRF", () => {
  const OURS = "jsw_csrftoken_aaaaaaaaaa";
  const forget = (name: string) => { document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 GMT`; };
  /** A page just opened: a fresh client, which knows no cookie's name, over an app that says its own. */
  const openPage = async () => {
    vi.resetModules();
    const fetchMock = vi.fn(async (url: string, _init: { headers: Headers }) =>
      jsonResponse(url.endsWith("/auth/session/") ? { csrf_token: "said-by-the-app", csrf_cookie: OURS } : { ok: true }));
    vi.stubGlobal("fetch", fetchMock);
    const { apiRequest: request } = await import("./client");
    return {
      request,
      write: () => request("/plans/", { method: "POST", body: "{}" }),
      /** Each request: its path and the token it carried. */
      asked: () => fetchMock.mock.calls.map(([url, init]) => [url.replace("/api/v1", ""), init.headers.get("X-CSRFToken")]),
    };
  };
  afterEach(() => ["jsw_csrftoken", OURS, "jsw_csrftoken_bbbbbbbbbb"].forEach(forget));

  it("asks the app for the token and its cookie's name at the first write, then reads that cookie anew each time", async () => {
    const page = await openPage();
    await page.write();
    document.cookie = `${OURS}=first`;
    await page.write();
    document.cookie = `${OURS}=rotated`;
    await page.write();
    expect(page.asked()).toEqual([
      ["/auth/session/", null], ["/plans/", "said-by-the-app"], ["/plans/", "first"], ["/plans/", "rotated"],
    ]);
  });

  it("never sends another app's token, nor one under the old name", async () => {
    document.cookie = "jsw_csrftoken=old";
    document.cookie = "jsw_csrftoken_bbbbbbbbbb=another-apps";
    document.cookie = `${OURS}=ours`;
    const page = await openPage();
    await page.write();
    await page.write();
    expect(page.asked().filter(([path]) => path === "/plans/").map(([, token]) => token)).toEqual(["said-by-the-app", "ours"]);
  });

  it("does not send X-CSRFToken on GET", async () => {
    document.cookie = `${OURS}=ours`;
    const page = await openPage();
    await page.request("/plans/");
    expect(page.asked()).toEqual([["/plans/", null]]);
  });

  it("asks the app for the token before each write in a frame, where the page can't read its cookies", async () => {
    const page = await openPage();
    await page.write();
    await page.write();
    expect(page.asked()).toEqual([
      ["/auth/session/", null], ["/plans/", "said-by-the-app"], ["/auth/session/", null], ["/plans/", "said-by-the-app"],
    ]);
  });
});
