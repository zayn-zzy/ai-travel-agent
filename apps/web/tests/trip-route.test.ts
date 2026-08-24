import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { POST } from "@/app/api/v1/trips/route";

const requestBody = JSON.stringify({ destination: "Kyoto" });

beforeEach(() => {
  vi.stubEnv("TRAVEL_PLANNER_WEB_ORIGIN", "https://web.example");
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("Trip create route handler", () => {
  it("keeps the HttpOnly token server-side and forwards correlation headers", async () => {
    process.env.TRAVEL_PLANNER_API_BASE_URL = "https://api.internal.example";
    const fetchMock = vi.fn<typeof fetch>(async () =>
      Response.json(
        { id: "trip-id" },
        {
          headers: {
            "X-Request-ID": "request-123",
            "X-Trace-ID": "a".repeat(32),
          },
          status: 201,
        },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    const request = new NextRequest("http://web.example/api/v1/trips", {
      body: requestBody,
      headers: {
        Cookie: "travel_planner_access_token=short-lived-secret-token",
        "Content-Type": "application/json",
        Origin: "https://web.example",
        "X-Request-ID": "request-123",
        traceparent: `00-${"a".repeat(32)}-${"b".repeat(16)}-01`,
      },
      method: "POST",
    });

    const response = await POST(request);

    expect(response.status).toBe(201);
    expect(response.headers.get("x-request-id")).toBe("request-123");
    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(String(url)).toBe("https://api.internal.example/api/v1/trips");
    const forwardedHeaders = new Headers(init?.headers);
    expect(forwardedHeaders.get("authorization")).toBe(
      "Bearer short-lived-secret-token",
    );
    expect(forwardedHeaders.get("cookie")).toBeNull();
    expect(init?.body).toBeInstanceOf(ArrayBuffer);
    expect(await response.text()).not.toContain("short-lived-secret-token");
  });

  it("returns sanitized RFC 9457 JSON when the upstream API is unavailable", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () => {
      throw new Error("socket failed with secret-token");
    });
    vi.stubGlobal("fetch", fetchMock);
    const request = new NextRequest("http://web.example/api/v1/trips", {
      body: requestBody,
      headers: { "Content-Type": "application/json", Origin: "https://web.example" },
      method: "POST",
    });

    const response = await POST(request);
    const problem: unknown = await response.json();

    expect(response.status).toBe(503);
    expect(response.headers.get("content-type")).toContain("application/problem+json");
    expect(problem).toMatchObject({
      code: "api_unavailable",
      status: 503,
      type: "urn:ai-travel-planner:problem:api_unavailable",
    });
    expect(JSON.stringify(problem)).not.toContain("secret-token");
  });

  it("rejects an oversized body before forwarding it", async () => {
    const fetchMock = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetchMock);
    const request = new NextRequest("http://web.example/api/v1/trips", {
      body: "x",
      headers: {
        "Content-Length": String(64 * 1024 + 1),
        "Content-Type": "application/json",
        Origin: "https://web.example",
      },
      method: "POST",
    });

    const response = await POST(request);

    expect(response.status).toBe(413);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("rejects a credentialed request from a different origin before forwarding", async () => {
    const fetchMock = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetchMock);
    const request = new NextRequest("https://web.example/api/v1/trips", {
      body: requestBody,
      headers: {
        Cookie: "travel_planner_access_token=short-lived-secret-token",
        "Content-Type": "text/plain",
        Origin: "https://attacker.example",
      },
      method: "POST",
    });

    const response = await POST(request);

    expect(response.status).toBe(403);
    await expect(response.json()).resolves.toMatchObject({ code: "csrf_check_failed" });
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
