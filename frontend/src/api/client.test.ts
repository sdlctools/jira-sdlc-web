import { describe, expect, it, vi } from "vitest";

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
  it("sends X-CSRFToken from the csrftoken cookie on POST", async () => {
    document.cookie = "jsw_csrftoken=test-token-123";
    const fetchMock = vi.fn(async () => jsonResponse({ ok: true }));
    vi.stubGlobal("fetch", fetchMock);
    await apiRequest("/auth/login/", { method: "POST", body: "{}" });
    expect((fetchMock.mock.calls[0] as unknown as [string, { headers: Headers }])[1].headers.get("X-CSRFToken")).toBe("test-token-123");
  });

  it("does not send X-CSRFToken on GET", async () => {
    document.cookie = "jsw_csrftoken=test-token-123";
    const fetchMock = vi.fn(async () => jsonResponse({ ok: true }));
    vi.stubGlobal("fetch", fetchMock);
    await apiRequest("/auth/session/");
    expect((fetchMock.mock.calls[0] as unknown as [string, { headers: Headers }])[1].headers.get("X-CSRFToken")).toBeNull();
  });

  it("asks the server for the token before each write in a frame, where the page can't read its cookies", async () => {
    document.cookie = "jsw_csrftoken=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
    const fetchMock = vi.fn(async (url: string) => jsonResponse(url.endsWith("/auth/session/") ? { csrf_token: "said-by-the-server" } : { ok: true }));
    vi.stubGlobal("fetch", fetchMock);
    const headersOf = (call: number) => (fetchMock.mock.calls[call] as unknown as [string, { headers: Headers }])[1].headers.get("X-CSRFToken");
    await apiRequest("/plans/", { method: "POST", body: "{}" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(headersOf(0)).toBeNull();
    vi.spyOn(window, "parent", "get").mockReturnValue({} as Window);
    await apiRequest("/plans/", { method: "POST", body: "{}" });
    expect(fetchMock.mock.calls.map(([url]) => url).slice(1)).toEqual(["/api/v1/auth/session/", "/api/v1/plans/"]);
    expect(headersOf(2)).toBe("said-by-the-server");
  });
});
