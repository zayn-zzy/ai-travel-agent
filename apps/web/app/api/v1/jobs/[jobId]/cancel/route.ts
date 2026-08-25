import type { NextRequest } from "next/server";

import {
  planningProblem,
  proxyPlanningRequest,
  safeResourceId,
} from "@/lib/api/planning-proxy";

type RouteContext = Readonly<{ params: Promise<{ jobId: string }> }>;

/** Request best-effort cancellation through the authenticated API boundary. */
export async function POST(request: NextRequest, context: RouteContext): Promise<Response> {
  const jobId = safeResourceId((await context.params).jobId);
  if (jobId === null) {
    return planningProblem(404, "not_found", "Resource not found", request.nextUrl.pathname);
  }
  return proxyPlanningRequest(request, {
    accept: "json",
    method: "POST",
    path: `/api/v1/jobs/${encodeURIComponent(jobId)}/cancel`,
    requireCsrf: true,
  });
}
