import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { GET as getEvents } from "@/app/api/v1/jobs/[jobId]/events/route";
import { GET as getJob } from "@/app/api/v1/jobs/[jobId]/route";
import { POST as cancelJob } from "@/app/api/v1/jobs/[jobId]/cancel/route";
import { POST as startPlan } from "@/app/api/v1/trips/[tripId]/plans/route";

const webOrigin = "https://web.example";

beforeEach(() => {
  vi.stubEnv("TRAVEL_PLANNER_API_BASE_URL", "https://api.internal.example");
  vi.stubEnv("TRAVEL_PLANNER_WEB_ORIGIN", webOrigin);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("planning BFF route handlers", () => {
  it("starts an idempotent job with the server-side bearer token and correlation headers", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () => Response.json({
      events_url: "/api/v1/jobs/job-1/events",
      job_id: "job-1",
      plan_id: "plan-1",
      replayed: false,
      status: "queued",
    }, { status: 202 }));
    vi.stubGlobal("fetch", fetchMock);
    const request = new NextRequest(`${webOrigin}/api/v1/trips/trip-1/plans`, {
      headers: {
        Cookie: "travel_planner_access_token=header.payload.signature",
        "Idempotency-Key": "trip-trip-1-attempt-1",
        Origin: webOrigin,
        "X-Request-ID": "request-123",
      },
      method: "POST",
    });

    const response = await startPlan(request, { params: Promise.resolve({ tripId: "trip-1" }) });

    expect(response.status).toBe(202);
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(String(url)).toBe("https://api.internal.example/api/v1/trips/trip-1/plans");
    const headers = new Headers(init?.headers);
    expect(headers.get("authorization")).toBe("Bearer header.payload.signature");
    expect(headers.get("idempotency-key")).toBe("trip-trip-1-attempt-1");
    expect(headers.get("x-request-id")).toBe("request-123");
    expect(headers.get("cookie")).toBeNull();
    expect(await response.text()).not.toContain("header.payload.signature");
  });

  it("rejects cross-origin cancellation and malformed resource identifiers before forwarding", async () => {
    const fetchMock = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetchMock);
    const cancelResponse = await cancelJob(
      new NextRequest(`${webOrigin}/api/v1/jobs/job-1/cancel`, {
        headers: { Origin: "https://attacker.example" },
        method: "POST",
      }),
      { params: Promise.resolve({ jobId: "job-1" }) },
    );
    const invalidResponse = await getJob(
      new NextRequest(`${webOrigin}/api/v1/jobs/bad`),
      { params: Promise.resolve({ jobId: "../secret" }) },
    );

    expect(cancelResponse.status).toBe(403);
    expect(invalidResponse.status).toBe(404);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("translates a numeric SSE replay cursor and cleans up the upstream stream on client cancel", async () => {
    const sourceCancel = vi.fn();
    const upstreamBody = new ReadableStream<Uint8Array>({
      cancel: sourceCancel,
      start(controller) {
        controller.enqueue(new TextEncoder().encode("id: 8\nevent: job.progress\ndata: {}\n\n"));
      },
    });
    const upstreamSignals: AbortSignal[] = [];
    const fetchMock = vi.fn<typeof fetch>(async (_input, init) => {
      if (init?.signal !== undefined && init.signal !== null) {
        upstreamSignals.push(init.signal);
      }
      return new Response(upstreamBody, {
        headers: { "Content-Type": "text/event-stream" },
        status: 200,
      });
    });
    vi.stubGlobal("fetch", fetchMock);
    const response = await getEvents(
      new NextRequest(`${webOrigin}/api/v1/jobs/job-1/events?last_event_id=7`),
      { params: Promise.resolve({ jobId: "job-1" }) },
    );

    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toContain("text/event-stream");
    expect(response.headers.get("x-accel-buffering")).toBe("no");
    const [, init] = fetchMock.mock.calls[0] ?? [];
    expect(new Headers(init?.headers).get("last-event-id")).toBe("7");

    const reader = response.body?.getReader();
    await reader?.read();
    await reader?.cancel("browser navigation");
    expect(sourceCancel).toHaveBeenCalledWith("browser navigation");
    expect(upstreamSignals[0]?.aborted).toBe(true);
  });

  it("rejects non-integer and oversized replay cursors without opening an upstream stream", async () => {
    const fetchMock = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetchMock);

    for (const cursor of ["event-7", "12345678901234567890"]) {
      const response = await getEvents(
        new NextRequest(`${webOrigin}/api/v1/jobs/job-1/events?last_event_id=${cursor}`),
        { params: Promise.resolve({ jobId: "job-1" }) },
      );
      expect(response.status).toBe(400);
      await expect(response.json()).resolves.toMatchObject({ code: "invalid_event_cursor" });
    }
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("returns a sanitized RFC problem when upstream planning is unavailable", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(async () => {
      throw new Error("socket leaked-secret");
    }));
    const response = await getJob(
      new NextRequest(`${webOrigin}/api/v1/jobs/job-1`),
      { params: Promise.resolve({ jobId: "job-1" }) },
    );
    const problem: unknown = await response.json();

    expect(response.status).toBe(503);
    expect(response.headers.get("content-type")).toContain("application/problem+json");
    expect(problem).toMatchObject({ code: "api_unavailable", status: 503 });
    expect(JSON.stringify(problem)).not.toContain("leaked-secret");
  });

  it("aborts an upstream request that does not return headers before the deadline", async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn<typeof fetch>(async (_input, init) =>
      await new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener(
          "abort",
          () => reject(new DOMException("aborted", "AbortError")),
          { once: true },
        );
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const responsePromise = getJob(
      new NextRequest(`${webOrigin}/api/v1/jobs/job-1`),
      { params: Promise.resolve({ jobId: "job-1" }) },
    );
    await vi.advanceTimersByTimeAsync(10_001);
    const response = await responsePromise;

    expect(response.status).toBe(503);
    await expect(response.json()).resolves.toMatchObject({ code: "api_unavailable" });
  });
});
