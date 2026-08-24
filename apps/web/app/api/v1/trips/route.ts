import type { ProblemDetails } from "@ai-travel/api-client";
import type { NextRequest } from "next/server";

import { ACCESS_TOKEN_COOKIE, configuredWebOrigin } from "@/lib/auth/cognito";

const MAX_REQUEST_BYTES = 64 * 1024;
const UPSTREAM_TIMEOUT_MS = 10_000;
const FORWARDED_RESPONSE_HEADERS = [
  "content-type",
  "traceparent",
  "www-authenticate",
  "x-request-id",
  "x-trace-id",
] as const;

/** Forward a Trip create request without exposing the Cognito token to browser JavaScript. */
export async function POST(request: NextRequest): Promise<Response> {
  let expectedOrigin: string;
  try {
    expectedOrigin = configuredWebOrigin().origin;
  } catch {
    return localProblem(503, "api_unavailable", "Travel API is unavailable");
  }
  if (request.headers.get("origin") !== expectedOrigin) {
    return localProblem(403, "csrf_check_failed", "Request origin is not allowed");
  }

  const contentLength = parseContentLength(request.headers.get("content-length"));
  if (contentLength !== null && contentLength > MAX_REQUEST_BYTES) {
    return localProblem(413, "request_too_large", "Request is too large");
  }

  const body = await request.arrayBuffer();
  if (body.byteLength > MAX_REQUEST_BYTES) {
    return localProblem(413, "request_too_large", "Request is too large");
  }

  let upstreamUrl: URL;
  try {
    upstreamUrl = new URL("/api/v1/trips", backendOrigin());
  } catch {
    return localProblem(503, "api_unavailable", "Travel API is unavailable");
  }

  const headers = new Headers({
    Accept: "application/json, application/problem+json",
    "Content-Type": "application/json",
  });
  const accessToken = request.cookies.get(ACCESS_TOKEN_COOKIE)?.value;
  if (accessToken !== undefined && accessToken.length > 0) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }
  forwardRequestHeader(request.headers, headers, "traceparent");
  forwardRequestHeader(request.headers, headers, "x-request-id");

  try {
    const upstream = await fetch(upstreamUrl, {
      body,
      cache: "no-store",
      headers,
      method: "POST",
      redirect: "error",
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
    const responseHeaders = new Headers();
    for (const name of FORWARDED_RESPONSE_HEADERS) {
      const value = upstream.headers.get(name);
      if (value !== null) {
        responseHeaders.set(name, value);
      }
    }
    responseHeaders.set("Cache-Control", "no-store");
    return new Response(upstream.body, {
      headers: responseHeaders,
      status: upstream.status,
    });
  } catch {
    return localProblem(503, "api_unavailable", "Travel API is unavailable");
  }
}

function backendOrigin(): URL {
  const configured = process.env.TRAVEL_PLANNER_API_BASE_URL?.trim();
  const url = new URL(configured || "http://127.0.0.1:8000");
  if ((url.protocol !== "http:" && url.protocol !== "https:") || url.username || url.password) {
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

function parseContentLength(value: string | null): number | null {
  if (value === null || !/^\d{1,10}$/.test(value)) {
    return null;
  }
  return Number(value);
}

function localProblem(status: number, code: string, title: string): Response {
  const problem = {
    code,
    detail: title,
    instance: "/api/v1/trips",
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
