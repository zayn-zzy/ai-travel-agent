import type { NextRequest } from "next/server";

import {
  planningProblem,
  proxyPlanningRequest,
  safeResourceId,
} from "@/lib/api/planning-proxy";

type RouteContext = Readonly<{ params: Promise<{ jobId: string }> }>;

/** Return the authenticated user's current planning-job snapshot. */
export async function GET(request: NextRequest, context: RouteContext): Promise<Response> {
  const jobId = safeResourceId((await context.params).jobId);
  if (jobId === null) {
    return planningProblem(404, "not_found", "Resource not found", request.nextUrl.pathname);
  }
  return proxyPlanningRequest(request, {
    accept: "json",
    method: "GET",
    path: `/api/v1/jobs/${encodeURIComponent(jobId)}`,
  });
}
