import type { TravelPlannerPaths } from "@ai-travel/api-client";

type OperationAt<Path extends string, Method extends string> =
  TravelPlannerPaths extends Record<Path, infer PathItem>
    ? PathItem extends Record<Method, infer Operation>
      ? Operation
      : never
    : never;

type JsonResponse<Operation, Status extends number> = Operation extends {
  responses: infer Responses;
}
  ? Responses extends Record<Status, infer Response>
    ? Response extends { content: { "application/json": infer Body } }
      ? Body
      : never
    : never
  : never;

export type GeneratedStartPlanResponse = JsonResponse<
  OperationAt<"/api/v1/trips/{trip_id}/plans", "post">,
  202
>;

export type GeneratedJobResponse = JsonResponse<
  OperationAt<"/api/v1/jobs/{job_id}", "get">,
  200
>;

export type GeneratedPlanResponse = JsonResponse<
  OperationAt<"/api/v1/plans/{plan_id}", "get">,
  200
>;

export type GeneratedPlanVersionResponse = JsonResponse<
  OperationAt<"/api/v1/plans/{plan_id}/versions/{version_no}", "get">,
  200
>;

type IsNever<Value> = [Value] extends [never] ? true : false;
type RequireGenerated<Value extends false> = Value;

/** Compile-time guard: every planning adapter must remain backed by generated OpenAPI. */
export type PlanningContractAssertions = readonly [
  RequireGenerated<IsNever<GeneratedStartPlanResponse>>,
  RequireGenerated<IsNever<GeneratedJobResponse>>,
  RequireGenerated<IsNever<GeneratedPlanResponse>>,
  RequireGenerated<IsNever<GeneratedPlanVersionResponse>>,
];

export type PlanningWireResponse<Generated> = Generated;

export type PlanningJobStatus =
  | "queued"
  | "running"
  | "succeeded"
  | "failed"
  | "cancelled"
  | "needs_input";

export type PlanStatus =
  | "queued"
  | "generating"
  | "ready"
  | "failed"
  | "needs_input"
  | "archived";

export type StartPlanResult = Readonly<{
  eventsUrl: string;
  jobId: string;
  planId: string;
  replayed: boolean;
  status: PlanningJobStatus;
}>;

export type PlanningJob = Readonly<{
  attemptCount: number;
  cancelRequested: boolean;
  createdAt: string;
  errorCode: string | null;
  finishedAt: string | null;
  id: string;
  latestEventId: string | null;
  latestEventPayload: Readonly<Record<string, unknown>>;
  maxAttempts: number;
  planId: string;
  progress: number;
  stage: string;
  startedAt: string | null;
  status: PlanningJobStatus;
  type: string;
}>;

export type PlanSummary = Readonly<{
  createdAt: string;
  currentJobId: string | null;
  currentVersionNo: number | null;
  id: string;
  status: PlanStatus;
  tripId: string;
  tripRevision: number;
  updatedAt: string;
}>;

export type PlanWarning = Readonly<{
  code: string;
  message: string;
  severity: "info" | "warning" | "error";
}>;

export type PlanSourceAttribution = Readonly<{
  text: string;
  url: string | null;
}>;

export type PlanSource = Readonly<{
  attributions: readonly PlanSourceAttribution[];
  expiresAt: string | null;
  id: string;
  provider: string;
  retrievedAt: string | null;
  url: string | null;
}>;

export type PlanWeather = Readonly<{
  condition: string | null;
  kind: "forecast" | "climate_estimate" | "unavailable";
  precipitationProbability: number | null;
  sourceIds: readonly string[];
  temperatureMaxC: number | null;
  temperatureMinC: number | null;
  warning: string | null;
}>;

export type PlanItem = Readonly<{
  durationMinutes: number | null;
  endAt: string | null;
  id: string;
  kind: string;
  latitude: number | null;
  longitude: number | null;
  name: string;
  notes: string | null;
  placeId: string | null;
  providerReferenceId: string | null;
  sequence: number;
  sourceIds: readonly string[];
  startAt: string | null;
  transportMode: string | null;
  travelMinutes: number | null;
}>;

export type PlanDay = Readonly<{
  id: string;
  items: readonly PlanItem[];
  localDate: string;
  notes: string | null;
  ordinal: number;
  theme: string | null;
  weather: PlanWeather | null;
  warnings: readonly PlanWarning[];
}>;

export type PlanCostItem = Readonly<{
  amountMaxMinor: number;
  amountMinMinor: number;
  category: string;
  confidence: string | null;
  currency: string;
  dayId: string | null;
  id: string;
  itineraryItemId: string | null;
  label: string;
  pricingBasis: string | null;
  quantity: number;
  sourceId: string | null;
}>;

export type PlanBudget = Readonly<{
  currency: string;
  status: "within" | "at_risk" | "over" | "incomplete" | "unknown";
  totalMaxMinor: number;
  totalMinMinor: number;
}>;

export type PlanVersion = Readonly<{
  budget: PlanBudget;
  costItems: readonly PlanCostItem[];
  days: readonly PlanDay[];
  id: string;
  planId: string;
  sources: readonly PlanSource[];
  summary: string | null;
  timezone: string;
  versionNo: number;
  warnings: readonly PlanWarning[];
}>;

export type PlanningEvent = Readonly<{
  createdAt: string;
  id: string;
  payload: Readonly<Record<string, unknown>>;
  progress: number;
  stage: string;
  status: PlanningJobStatus;
  type: string;
}>;

export type PlanningApi = Readonly<{
  cancelJob: (jobId: string) => Promise<PlanningJob>;
  getJob: (jobId: string) => Promise<PlanningJob>;
  getPlan: (planId: string) => Promise<PlanSummary>;
  getPlanVersion: (planId: string, versionNo: number) => Promise<PlanVersion>;
}>;

export type ProgressEventHandlers = Readonly<{
  onError: () => void;
  onEvent: (event: PlanningEvent) => void;
  onOpen: () => void;
}>;

export type ProgressSubscription = Readonly<{ close: () => void }>;

export type ProgressSubscriber = (
  jobId: string,
  lastEventId: string | null,
  handlers: ProgressEventHandlers,
) => ProgressSubscription;
