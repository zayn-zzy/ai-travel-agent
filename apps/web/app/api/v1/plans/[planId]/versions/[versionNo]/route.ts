import type { NextRequest } from "next/server";

import {
  planningProblem,
  proxyPlanningRequest,
  safeResourceId,
  safeVersionNumber,
} from "@/lib/api/planning-proxy";

type RouteContext = Readonly<{
  params: Promise<{ planId: string; versionNo: string }>;
}>;

/** Return one immutable itinerary version through the same-origin boundary. */
export async function GET(request: NextRequest, context: RouteContext): Promise<Response> {
  const { planId: rawPlanId, versionNo: rawVersionNo } = await context.params;
  const planId = safeResourceId(rawPlanId);
  const versionNo = safeVersionNumber(rawVersionNo);
  if (planId === null || versionNo === null) {
    return planningProblem(404, "not_found", "Resource not found", request.nextUrl.pathname);
  }
  return proxyPlanningRequest(request, {
    accept: "json",
    method: "GET",
    path: `/api/v1/plans/${encodeURIComponent(planId)}/versions/${versionNo}`,
  });
}
