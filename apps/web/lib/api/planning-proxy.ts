import type { ProblemDetails } from "@ai-travel/api-client";
import type { NextRequest } from "next/server";

import { ACCESS_TOKEN_COOKIE, configuredWebOrigin } from "@/lib/auth/cognito";

const UPSTREAM_CONNECT_TIMEOUT_MS = 10_000;
const RESOURCE_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/;
const IDEMPOTENCY_KEY_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/;
const EVENT_ID_PATTERN = /^\d{1,19}$/;
const FORWARDED_RESPONSE_HEADERS = [
  "allow",
  "content-type",
  "retry-after",
  "traceparent",
  "www-authenticate",
  "x-request-id",
  "x-trace-id",
] as const;

type ProxyPlanningOptions = Readonly<{
  accept: "json" | "event-stream";
  idempotencyKey?: string | null;
  lastEventId?: string | null;
  method: "GET" | "POST";
  path: string;
  requireCsrf?: boolean;
}>;

export function safeResourceId(value: string): string | null {
  return RESOURCE_ID_PATTERN.test(value) ? value : null;
}

export function safeVersionNumber(value: string): string | null {
  if (!/^\d{1,6}$/.test(value)) {
    return null;
  }
  const parsed = Number(value);
  return Number.isSafeInteger(parsed) && parsed >= 1 ? String(parsed) : null;
}

export async function proxyPlanningRequest(
  request: NextRequest,
  options: ProxyPlanningOptions,
): Promise<Response> {
  if (options.requireCsrf === true) {
    let expectedOrigin: string;
    try {
      expectedOrigin = configuredWebOrigin().origin;
    } catch {
      return planningProblem(503, "api_unavailable", "Travel API is unavailable", request.nextUrl.pathname);
    }
    if (request.headers.get("origin") !== expectedOrigin) {
      return planningProblem(403, "csrf_check_failed", "Request origin is not allowed", request.nextUrl.pathname);
    }
  }

  const headers = new Headers({
    Accept:
      options.accept === "event-stream"
        ? "text/event-stream"
        : "application/json, application/problem+json",
  });
  const accessToken = request.cookies.get(ACCESS_TOKEN_COOKIE)?.value;
  if (accessToken !== undefined && accessToken.length > 0) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }
  forwardRequestHeader(request.headers, headers, "traceparent");
  forwardRequestHeader(request.headers, headers, "x-request-id");

  if (options.idempotencyKey !== undefined) {
    if (
      options.idempotencyKey === null ||
      !IDEMPOTENCY_KEY_PATTERN.test(options.idempotencyKey)
    ) {
      return planningProblem(
        400,
        "invalid_idempotency_key",
        "A valid Idempotency-Key is required",
        request.nextUrl.pathname,
      );
    }
    headers.set("Idempotency-Key", options.idempotencyKey);
  }

  if (options.lastEventId !== undefined && options.lastEventId !== null) {
    if (!EVENT_ID_PATTERN.test(options.lastEventId)) {
      return planningProblem(
        400,
        "invalid_event_cursor",
        "The event cursor is invalid",
        request.nextUrl.pathname,
      );
    }
    headers.set("Last-Event-ID", options.lastEventId);
  }

  let upstreamUrl: URL;
  try {
    upstreamUrl = new URL(options.path, backendOrigin());
  } catch {
    return planningProblem(503, "api_unavailable", "Travel API is unavailable", request.nextUrl.pathname);
  }

  const controller = new AbortController();
  const abortUpstream = () => controller.abort();
  let cleanedUp = false;
  const cleanup = () => {
    if (cleanedUp) {
      return;
    }
    cleanedUp = true;
    clearTimeout(connectTimeout);
    request.signal.removeEventListener("abort", abortUpstream);
  };
  if (request.signal.aborted) {
    controller.abort();
  } else {
    request.signal.addEventListener("abort", abortUpstream, { once: true });
  }
  const connectTimeout = setTimeout(abortUpstream, UPSTREAM_CONNECT_TIMEOUT_MS);

  try {
    const upstream = await fetch(upstreamUrl, {
      cache: "no-store",
      headers,
      method: options.method,
      redirect: "error",
      signal: controller.signal,
    });
    // SSE is intentionally long-lived after headers arrive. JSON bodies retain
    // the same deadline until EOF so a stalled upstream cannot pin a BFF request.
    if (options.accept === "event-stream") {
      clearTimeout(connectTimeout);
    }

    const responseHeaders = new Headers();
    for (const name of FORWARDED_RESPONSE_HEADERS) {
      const value = upstream.headers.get(name);
      if (value !== null) {
        responseHeaders.set(name, value);
      }
    }
    responseHeaders.set("Cache-Control", "no-store");
    if (options.accept === "event-stream" && upstream.ok) {
      responseHeaders.set("Content-Type", "text/event-stream; charset=utf-8");
      responseHeaders.set("Connection", "keep-alive");
      responseHeaders.set("X-Accel-Buffering", "no");
    }
    const body = upstream.body === null ? null : cancellableBody(upstream.body, controller, cleanup);
    if (body === null) {
      cleanup();
    }
    return new Response(body, {
      headers: responseHeaders,
      status: upstream.status,
    });
  } catch {
    cleanup();
    return planningProblem(503, "api_unavailable", "Travel API is unavailable", request.nextUrl.pathname);
  }
}

function cancellableBody(
  upstreamBody: ReadableStream<Uint8Array>,
  controller: AbortController,
  cleanup: () => void,
): ReadableStream<Uint8Array> {
  const reader = upstreamBody.getReader();
  return new ReadableStream<Uint8Array>({
    async cancel(reason: unknown) {
      controller.abort();
      try {
        await reader.cancel(reason);
      } finally {
        cleanup();
      }
    },
    async pull(destination) {
      try {
        const chunk = await reader.read();
        if (chunk.done) {
          destination.close();
          cleanup();
          return;
        }
        destination.enqueue(chunk.value);
      } catch (error) {
        destination.error(error);
        cleanup();
      }
    },
  });
}

function backendOrigin(): URL {
  const configured = process.env.TRAVEL_PLANNER_API_BASE_URL?.trim();
  const url = new URL(configured || "http://127.0.0.1:8000");
  if (
    (url.protocol !== "http:" && url.protocol !== "https:") ||
    url.username ||
    url.password ||
    (url.pathname !== "/" && url.pathname !== "") ||
    url.search ||
    url.hash
  ) {
    throw new Error("invalid API origin");
  }
  return url;
}

function forwardRequestHeader(source: Headers, destination: Headers, name: string): void {
  const value = source.get(name);
  if (value !== null) {
    destination.set(name, value);
  }
}

export function planningProblem(
  status: number,
  code: string,
  title: string,
  instance: string,
): Response {
  const problem = {
    code,
    detail: title,
    instance,
    request_id: "unavailable",
    status,
    title,
    trace_id: "unavailable",
    type: `urn:ai-travel-planner:problem:${code}`,
  } satisfies ProblemDetails;
  return Response.json(problem, {
    headers: {
      "Cache-Control": "no-store",
      "Content-Type": "application/problem+json",
    },
    status,
  });
}
