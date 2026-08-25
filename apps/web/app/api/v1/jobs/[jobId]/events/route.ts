import type { NextRequest } from "next/server";

import {
  planningProblem,
  proxyPlanningRequest,
  safeResourceId,
} from "@/lib/api/planning-proxy";

type RouteContext = Readonly<{ params: Promise<{ jobId: string }> }>;

/** Stream authenticated progress and translate a refresh cursor into Last-Event-ID. */
export async function GET(request: NextRequest, context: RouteContext): Promise<Response> {
  const jobId = safeResourceId((await context.params).jobId);
  if (jobId === null) {
    return planningProblem(404, "not_found", "Resource not found", request.nextUrl.pathname);
  }
  return proxyPlanningRequest(request, {
    accept: "event-stream",
    lastEventId:
      request.headers.get("last-event-id") ?? request.nextUrl.searchParams.get("last_event_id"),
    method: "GET",
    path: `/api/v1/jobs/${encodeURIComponent(jobId)}/events`,
  });
}
