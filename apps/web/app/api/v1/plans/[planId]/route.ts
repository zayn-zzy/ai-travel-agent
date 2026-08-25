import type { NextRequest } from "next/server";

import {
  planningProblem,
  proxyPlanningRequest,
  safeResourceId,
} from "@/lib/api/planning-proxy";

type RouteContext = Readonly<{ params: Promise<{ planId: string }> }>;

/** Return an owned plan summary through the same-origin authenticated boundary. */
export async function GET(request: NextRequest, context: RouteContext): Promise<Response> {
  const planId = safeResourceId((await context.params).planId);
  if (planId === null) {
    return planningProblem(404, "not_found", "Resource not found", request.nextUrl.pathname);
  }
  return proxyPlanningRequest(request, {
    accept: "json",
    method: "GET",
    path: `/api/v1/plans/${encodeURIComponent(planId)}`,
  });
}
