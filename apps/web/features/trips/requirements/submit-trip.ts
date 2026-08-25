import {
  createTravelPlannerClient,
  type ProblemDetails,
  type TripResponse,
} from "@ai-travel/api-client";

import { startPlan } from "@/features/plans/api";
import type { StartPlanResult } from "@/features/plans/types";

import { toTripCreate, type TripDraft } from "./draft";

export type TripSubmissionResult =
  | Readonly<{ kind: "success"; trip: TripResponse }>
  | Readonly<{ kind: "problem"; problem: ProblemDetails }>
  | Readonly<{ kind: "network_error" }>;

export type TripSubmitter = (draft: TripDraft) => Promise<TripSubmissionResult>;
export type PlanStarter = (tripId: string, idempotencyKey: string) => Promise<StartPlanResult>;

export const startPlanWithSameOrigin: PlanStarter = startPlan;

export const submitTripWithGeneratedClient: TripSubmitter = async (draft) => {
  // The same-origin route handler reads the secure HttpOnly Cognito session
  // cookie and forwards only the short-lived access token to FastAPI.
  const client = createTravelPlannerClient({ baseUrl: "" });
  try {
    const { data, error } = await client.POST("/api/v1/trips", {
      body: toTripCreate(draft),
    });
    if (data !== undefined) {
      return { kind: "success", trip: data };
    }
    if (isProblemDetails(error)) {
      return { kind: "problem", problem: error };
    }
    return { kind: "network_error" };
  } catch {
    return { kind: "network_error" };
  }
};

function isProblemDetails(value: unknown): value is ProblemDetails {
  return (
    isRecord(value) &&
    typeof value.type === "string" &&
    typeof value.title === "string" &&
    typeof value.status === "number" &&
    typeof value.detail === "string" &&
    typeof value.instance === "string" &&
    typeof value.code === "string" &&
    typeof value.request_id === "string" &&
    typeof value.trace_id === "string" &&
    (value.errors === undefined ||
      value.errors === null ||
      (Array.isArray(value.errors) && value.errors.every(isValidationIssue)))
  );
}

function isValidationIssue(value: unknown): boolean {
  return (
    isRecord(value) &&
    Array.isArray(value.location) &&
    value.location.every((part) => typeof part === "string") &&
    typeof value.message === "string" &&
    typeof value.error_type === "string"
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}
