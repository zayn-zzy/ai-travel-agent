import type { NextRequest } from "next/server";

import {
  planningProblem,
  proxyPlanningRequest,
  safeResourceId,
} from "@/lib/api/planning-proxy";

type RouteContext = Readonly<{ params: Promise<{ tripId: string }> }>;

/** Start an idempotent planning job without exposing the Cognito token to the browser. */
export async function POST(request: NextRequest, context: RouteContext): Promise<Response> {
  const tripId = safeResourceId((await context.params).tripId);
  if (tripId === null) {
    return planningProblem(404, "not_found", "Resource not found", request.nextUrl.pathname);
  }
  return proxyPlanningRequest(request, {
    accept: "json",
    idempotencyKey: request.headers.get("idempotency-key"),
    method: "POST",
    path: `/api/v1/trips/${encodeURIComponent(tripId)}/plans`,
    requireCsrf: true,
  });
}
