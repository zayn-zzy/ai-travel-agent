import type {
  GeneratedJobResponse,
  GeneratedPlanResponse,
  GeneratedPlanVersionResponse,
  GeneratedStartPlanResponse,
  PlanBudget,
  PlanCostItem,
  PlanDay,
  PlanItem,
  PlanSource,
  PlanSourceAttribution,
  PlanSummary,
  PlanVersion,
  PlanWarning,
  PlanWeather,
  PlanningApi,
  PlanningEvent,
  PlanningJob,
  PlanningJobStatus,
  PlanningWireResponse,
  ProgressSubscriber,
  StartPlanResult,
} from "./types";

const JOB_STATUSES = new Set<PlanningJobStatus>([
  "queued",
  "running",
  "succeeded",
  "failed",
  "cancelled",
  "needs_input",
]);
const PLAN_STATUSES = new Set([
  "queued",
  "generating",
  "ready",
  "failed",
  "needs_input",
  "archived",
]);
const EVENT_TYPES = [
  "job.queued",
  "job.started",
  "job.stage_changed",
  "job.progress",
  "job.retry_scheduled",
  "job.needs_input",
  "job.completed",
  "job.failed",
  "job.cancelled",
] as const;

const WARNING_MESSAGES: Readonly<Record<string, string>> = {
  budget_at_risk: "费用估算可能接近预算上限，请预留额外余量。",
  opening_hours: "部分地点缺少可靠营业时间，请在出发前向场所确认。",
  opening_hours_unknown: "部分地点缺少可靠营业时间，请在出发前向场所确认。",
  place_details_unavailable: "部分地点详情暂时不可用，请在出发前再次核实。",
  place_search_unavailable: "部分地点检索暂时不可用，当前行程可能缺少备选项。",
  routing_degraded: "部分交通路线只能提供降级估算，请在出发前核对。",
  walking_route_caution: "步行路线可能包含不适宜路段，请结合现场情况判断。",
  weather_outside_supported_window: "出行日期超出天气预报范围，当前仅供行程准备参考。",
  weather_range: "远期日期仅提供气候参考值，请在临近出发时再次确认天气。",
  weather_unavailable: "天气信息暂时不可用，请在临近出发时再次确认。",
};
const UNKNOWN_WARNING_MESSAGE = "部分信息暂时无法核实，请在出发前再次确认。";

export class PlanningApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly traceId: string | null;

  constructor(status: number, code = "planning_request_failed", traceId: string | null = null) {
    super("Planning request failed");
    this.name = "PlanningApiError";
    this.status = status;
    this.code = code;
    this.traceId = traceId;
  }
}

export const planningApi: PlanningApi = {
  async cancelJob(jobId) {
    return normalizeJob(
      await requestJson<PlanningWireResponse<GeneratedJobResponse>>(
        `/api/v1/jobs/${encodeURIComponent(jobId)}/cancel`,
        { method: "POST" },
      ),
    );
  },
  async getJob(jobId) {
    return normalizeJob(
      await requestJson<PlanningWireResponse<GeneratedJobResponse>>(
        `/api/v1/jobs/${encodeURIComponent(jobId)}`,
      ),
    );
  },
  async getPlan(planId) {
    return normalizePlan(
      await requestJson<PlanningWireResponse<GeneratedPlanResponse>>(
        `/api/v1/plans/${encodeURIComponent(planId)}`,
      ),
    );
  },
  async getPlanVersion(planId, versionNo) {
    return normalizeVersion(
      await requestJson<PlanningWireResponse<GeneratedPlanVersionResponse>>(
        `/api/v1/plans/${encodeURIComponent(planId)}/versions/${encodeURIComponent(String(versionNo))}`,
      ),
    );
  },
};

export async function startPlan(tripId: string, idempotencyKey: string): Promise<StartPlanResult> {
  const data = await requestJson<PlanningWireResponse<GeneratedStartPlanResponse>>(
    `/api/v1/trips/${encodeURIComponent(tripId)}/plans`,
    {
      headers: { "Idempotency-Key": idempotencyKey },
      method: "POST",
    },
  );
  const record = requireRecord(data);
  return {
    eventsUrl: requireString(record, "events_url"),
    jobId: requireString(record, "job_id"),
    planId: requireString(record, "plan_id"),
    replayed: optionalBoolean(record, "replayed") ?? false,
    status: requireJobStatus(record.status),
  };
}

export const subscribeToPlanningProgress: ProgressSubscriber = (
  jobId,
  lastEventId,
  handlers,
) => {
  const query = lastEventId === null ? "" : `?last_event_id=${encodeURIComponent(lastEventId)}`;
  const source = new EventSource(`/api/v1/jobs/${encodeURIComponent(jobId)}/events${query}`);
  source.onopen = () => handlers.onOpen();
  source.onerror = () => handlers.onError();
  for (const eventType of EVENT_TYPES) {
    source.addEventListener(eventType, (rawEvent) => {
      if (rawEvent instanceof MessageEvent) {
        try {
          const event = normalizeEvent(parseJson(rawEvent.data));
          if (rawEvent.lastEventId && !/^\d{1,19}$/.test(rawEvent.lastEventId)) {
            throw new PlanningApiError(502, "invalid_event_data");
          }
          handlers.onEvent(
            rawEvent.lastEventId && rawEvent.lastEventId !== event.id
              ? { ...event, id: rawEvent.lastEventId }
              : event,
          );
        } catch {
          handlers.onError();
        }
      }
    });
  }
  return { close: () => source.close() };
};

async function requestJson<ResponseBody = unknown>(
  path: string,
  init?: RequestInit,
): Promise<ResponseBody> {
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      cache: "no-store",
      credentials: "same-origin",
      headers: {
        Accept: "application/json, application/problem+json",
        ...init?.headers,
      },
    });
  } catch {
    throw new PlanningApiError(503, "network_error");
  }
  const data = await safeResponseJson(response);
  if (!response.ok) {
    const problem = isRecord(data) ? data : {};
    throw new PlanningApiError(
      response.status,
      optionalString(problem, "code") ?? "planning_request_failed",
      safeTraceId(optionalString(problem, "trace_id")),
    );
  }
  return data as ResponseBody;
}

async function safeResponseJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    throw new PlanningApiError(502, "invalid_api_response");
  }
}

function normalizeJob(
  data: PlanningWireResponse<GeneratedJobResponse>,
): PlanningJob {
  const record = requireRecord(data);
  const latestEvent = isRecord(record.latest_event) ? record.latest_event : {};
  const latestPayload = isRecord(latestEvent.payload)
    ? normalizeEventPayload(latestEvent.payload)
    : isRecord(record.latest_event_payload)
      ? normalizeEventPayload(record.latest_event_payload)
      : {};
  const topLevelQuestionCodes = stableCodeArray(record.question_codes);
  return {
    attemptCount: optionalInteger(record, "attempt_count") ?? 0,
    cancelRequested: optionalBoolean(record, "cancel_requested") ?? false,
    createdAt: requireString(record, "created_at"),
    errorCode: optionalString(record, "error_code"),
    finishedAt: optionalString(record, "finished_at"),
    id: requireString(record, "id"),
    latestEventId: optionalEventId(record.latest_event_id ?? latestEvent.id),
    latestEventPayload: topLevelQuestionCodes.length > 0
      ? { ...latestPayload, question_codes: topLevelQuestionCodes }
      : latestPayload,
    maxAttempts: optionalInteger(record, "max_attempts") ?? 1,
    planId: requireString(record, "plan_id"),
    progress: boundedNumber(record.progress, 0, 100),
    stage: requireString(record, "stage"),
    startedAt: optionalString(record, "started_at"),
    status: requireJobStatus(record.status),
    type: requireString(record, "type"),
  };
}

function normalizePlan(
  data: PlanningWireResponse<GeneratedPlanResponse>,
): PlanSummary {
  const record = requireRecord(data);
  const rawStatus = requireString(record, "status");
  if (!PLAN_STATUSES.has(rawStatus)) {
    throw new PlanningApiError(502, "invalid_api_response");
  }
  return {
    createdAt: requireString(record, "created_at"),
    currentJobId: optionalString(record, "current_job_id"),
    currentVersionNo: optionalInteger(record, "current_version_no"),
    id: requireString(record, "id"),
    status: rawStatus as PlanSummary["status"],
    tripId: requireString(record, "trip_id"),
    tripRevision: requireInteger(record, "trip_revision"),
    updatedAt: requireString(record, "updated_at"),
  };
}

function normalizeVersion(
  data: PlanningWireResponse<GeneratedPlanVersionResponse>,
): PlanVersion {
  const record = requireRecord(data);
  const costItems = arrayOfRecords(record.cost_items).map(normalizeCostItem);
  return {
    budget: normalizeBudget(record, costItems),
    costItems,
    days: arrayOfRecords(record.days).map(normalizeDay).sort((left, right) => left.ordinal - right.ordinal),
    id: requireString(record, "id"),
    planId: requireString(record, "plan_id"),
    sources: arrayOfRecords(record.sources).map(normalizeSource),
    summary: optionalString(record, "summary"),
    timezone: requireIanaTimeZone(record, "timezone"),
    versionNo: requireInteger(record, "version_no"),
    warnings: normalizeWarnings(record.warnings),
  };
}

function requireIanaTimeZone(record: Record<string, unknown>, key: string): string {
  const value = requireString(record, key);
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: value }).format(0);
  } catch {
    throw new PlanningApiError(502, "invalid_api_response");
  }
  return value;
}

function normalizeDay(record: Record<string, unknown>): PlanDay {
  return {
    id: requireString(record, "id"),
    items: arrayOfRecords(record.items).map(normalizeItem).sort((left, right) => left.sequence - right.sequence),
    localDate: requireString(record, "local_date"),
    notes: optionalString(record, "notes"),
    ordinal: requireInteger(record, "ordinal"),
    theme: optionalString(record, "theme"),
    weather: record.weather === null || record.weather === undefined
      ? null
      : normalizeWeather(requireRecord(record.weather)),
    warnings: normalizeWarnings(record.warnings),
  };
}

function normalizeItem(record: Record<string, unknown>): PlanItem {
  const place = isRecord(record.place) ? record.place : {};
  const coordinates = isRecord(record.coordinates) ? record.coordinates : {};
  return {
    durationMinutes: optionalInteger(record, "duration_minutes"),
    endAt: optionalString(record, "end_at"),
    id: requireString(record, "id"),
    kind: requireString(record, "kind"),
    latitude: optionalCoordinate(
      record.latitude ?? coordinates.latitude ?? place.latitude,
      -90,
      90,
    ),
    longitude: optionalCoordinate(
      record.longitude ?? coordinates.longitude ?? place.longitude,
      -180,
      180,
    ),
    name:
      optionalString(record, "title") ??
      optionalString(record, "name") ??
      optionalString(record, "place_name") ??
      "未命名安排",
    notes: optionalString(record, "notes"),
    placeId: optionalString(record, "place_id"),
    providerReferenceId:
      optionalString(record, "provider_reference_id") ??
      optionalString(record, "provider_place_id"),
    sequence: requireInteger(record, "sequence"),
    sourceIds: stringArray(record.source_ids),
    startAt: optionalString(record, "start_at"),
    transportMode: optionalString(record, "transport_mode"),
    travelMinutes: optionalInteger(record, "travel_minutes"),
  };
}

function normalizeCostItem(record: Record<string, unknown>): PlanCostItem {
  const amount = optionalInteger(record, "amount_minor");
  return {
    amountMaxMinor:
      optionalInteger(record, "amount_max_minor") ??
      optionalInteger(record, "upper_minor") ??
      amount ??
      0,
    amountMinMinor:
      optionalInteger(record, "amount_min_minor") ??
      optionalInteger(record, "lower_minor") ??
      amount ??
      0,
    category: requireString(record, "category"),
    confidence: optionalString(record, "confidence"),
    currency: requireString(record, "currency"),
    dayId: optionalString(record, "day_id"),
    id: requireString(record, "id"),
    itineraryItemId: optionalString(record, "itinerary_item_id"),
    label:
      optionalString(record, "label") ??
      optionalString(record, "description") ??
      requireString(record, "category"),
    pricingBasis: optionalString(record, "pricing_basis"),
    quantity: optionalInteger(record, "quantity") ?? 1,
    sourceId: optionalString(record, "source_id"),
  };
}

function normalizeBudget(
  version: Record<string, unknown>,
  costItems: readonly PlanCostItem[],
): PlanBudget {
  const budget = isRecord(version.budget) ? version.budget : version;
  const currency =
    optionalString(budget, "currency") ?? costItems.find((item) => item.currency)?.currency ?? "JPY";
  const rawStatus = optionalString(budget, "status") ?? optionalString(version, "budget_status") ?? "unknown";
  const allowedStatuses = new Set<PlanBudget["status"]>([
    "within",
    "at_risk",
    "over",
    "incomplete",
    "unknown",
  ]);
  return {
    currency,
    status: allowedStatuses.has(rawStatus as PlanBudget["status"])
      ? (rawStatus as PlanBudget["status"])
      : "unknown",
    totalMaxMinor:
      optionalInteger(budget, "total_max_minor") ??
      optionalInteger(version, "total_cost_upper_minor") ??
      optionalInteger(version, "total_cost_minor") ??
      costItems.reduce((total, item) => total + item.amountMaxMinor, 0),
    totalMinMinor:
      optionalInteger(budget, "total_min_minor") ??
      optionalInteger(version, "total_cost_lower_minor") ??
      optionalInteger(version, "total_cost_minor") ??
      costItems.reduce((total, item) => total + item.amountMinMinor, 0),
  };
}

function normalizeWeather(record: Record<string, unknown>): PlanWeather {
  const rawKind =
    optionalString(record, "kind") ?? optionalString(record, "data_kind") ?? "unavailable";
  const kind: PlanWeather["kind"] =
    rawKind === "forecast"
      ? "forecast"
      : rawKind === "climate_normal" || rawKind === "climate_estimate"
        ? "climate_estimate"
        : "unavailable";
  return {
    condition: optionalString(record, "condition"),
    kind,
    precipitationProbability:
      optionalFiniteNumber(record, "precipitation_probability") ??
      optionalFiniteNumber(record, "precipitation_probability_percent"),
    sourceIds: sourceIds(record),
    temperatureMaxC:
      optionalFiniteNumber(record, "temperature_max_c") ??
      optionalFiniteNumber(record, "temperature_max_celsius"),
    temperatureMinC:
      optionalFiniteNumber(record, "temperature_min_c") ??
      optionalFiniteNumber(record, "temperature_min_celsius"),
    warning:
      optionalString(record, "warning") ?? optionalString(record, "unavailable_reason"),
  };
}

function normalizeSource(record: Record<string, unknown>): PlanSource {
  return {
    attributions: normalizeAttributions(record.attributions ?? record.attributions_json),
    expiresAt: optionalString(record, "expires_at"),
    id: requireString(record, "id"),
    provider:
      optionalString(record, "provider") ?? optionalString(record, "provider_id") ?? "未知来源",
    retrievedAt: optionalString(record, "retrieved_at"),
    url: safeHttpUrl(optionalString(record, "source_url") ?? optionalString(record, "url")),
  };
}

function normalizeAttributions(value: unknown): readonly PlanSourceAttribution[] {
  if (!Array.isArray(value)) {
    return [];
  }
  return value.flatMap((entry): PlanSourceAttribution[] => {
    if (typeof entry === "string") {
      return entry.trim() ? [{ text: entry, url: null }] : [];
    }
    if (!isRecord(entry)) {
      return [];
    }
    const text = optionalString(entry, "text") ?? optionalString(entry, "name");
    return text === null ? [] : [{ text, url: safeHttpUrl(optionalString(entry, "url")) }];
  });
}

function normalizeWarnings(value: unknown): readonly PlanWarning[] {
  if (!Array.isArray(value)) {
    return [];
  }
  return value.flatMap((entry, index): PlanWarning[] => {
    if (typeof entry === "string") {
      const code = stableCode(entry) ?? `warning_${index + 1}`;
      return [{
        code,
        message: WARNING_MESSAGES[code] ?? UNKNOWN_WARNING_MESSAGE,
        severity: "warning",
      }];
    }
    if (!isRecord(entry)) {
      return [];
    }
    const code = stableCode(optionalString(entry, "code")) ?? `warning_${index + 1}`;
    return [{
      code,
      message: WARNING_MESSAGES[code] ?? UNKNOWN_WARNING_MESSAGE,
      severity: "warning",
    }];
  });
}

export function normalizeEvent(data: unknown): PlanningEvent {
  const record = requireRecord(data);
  return {
    createdAt: requireString(record, "created_at"),
    id: requireEventId(record.id),
    payload: isRecord(record.payload) ? normalizeEventPayload(record.payload) : {},
    progress: boundedNumber(record.progress, 0, 100),
    stage: requireString(record, "stage"),
    status: requireJobStatus(record.status),
    type: requireString(record, "type"),
  };
}

function normalizeEventPayload(value: Record<string, unknown>): Readonly<Record<string, unknown>> {
  const payload: Record<string, unknown> = {};
  const code = stableCode(value.code);
  if (code !== null) {
    payload.code = code;
  }
  for (const key of ["attempt", "retry_after_seconds", "version_no"] as const) {
    const number = optionalInteger(value, key);
    if (number !== null) {
      payload[key] = number;
    }
  }
  const questionCodes = stableCodeArray(value.question_codes);
  if (questionCodes.length > 0) {
    payload.question_codes = questionCodes;
  }
  const warningCodes = stableCodeArray(value.warning_codes);
  if (warningCodes.length > 0) {
    payload.warning_codes = warningCodes;
  }
  return payload;
}

function stableCodeArray(value: unknown): readonly string[] {
  return Array.isArray(value)
    ? [...new Set(value.flatMap((item) => {
        const code = stableCode(item);
        return code === null ? [] : [code];
      }))].slice(0, 20)
    : [];
}

function stableCode(value: unknown): string | null {
  return typeof value === "string" && /^[a-z][a-z0-9_]{1,63}$/.test(value)
    ? value
    : null;
}

function parseJson(value: string): unknown {
  try {
    return JSON.parse(value) as unknown;
  } catch {
    throw new PlanningApiError(502, "invalid_event_data");
  }
}

function requireJobStatus(value: unknown): PlanningJobStatus {
  if (typeof value !== "string" || !JOB_STATUSES.has(value as PlanningJobStatus)) {
    throw new PlanningApiError(502, "invalid_api_response");
  }
  return value as PlanningJobStatus;
}

function requireRecord(value: unknown): Record<string, unknown> {
  if (!isRecord(value)) {
    throw new PlanningApiError(502, "invalid_api_response");
  }
  return value;
}

function arrayOfRecords(value: unknown): Record<string, unknown>[] {
  if (!Array.isArray(value) || !value.every(isRecord)) {
    throw new PlanningApiError(502, "invalid_api_response");
  }
  return value;
}

function requireString(record: Record<string, unknown>, field: string): string {
  const value = optionalString(record, field);
  if (value === null) {
    throw new PlanningApiError(502, "invalid_api_response");
  }
  return value;
}

function optionalString(record: Record<string, unknown>, field: string): string | null {
  const value = record[field];
  return typeof value === "string" && value.trim().length > 0 && value.length <= 4096
    ? value
    : null;
}

function requireInteger(record: Record<string, unknown>, field: string): number {
  const value = optionalInteger(record, field);
  if (value === null) {
    throw new PlanningApiError(502, "invalid_api_response");
  }
  return value;
}

function optionalInteger(record: Record<string, unknown>, field: string): number | null {
  const value = record[field];
  return typeof value === "number" && Number.isSafeInteger(value) ? value : null;
}

function optionalBoolean(record: Record<string, unknown>, field: string): boolean | null {
  const value = record[field];
  return typeof value === "boolean" ? value : null;
}

function optionalFiniteNumber(record: Record<string, unknown>, field: string): number | null {
  const value = record[field];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function boundedNumber(value: unknown, minimum: number, maximum: number): number {
  if (typeof value !== "number" || !Number.isFinite(value) || value < minimum || value > maximum) {
    throw new PlanningApiError(502, "invalid_api_response");
  }
  return value;
}

function optionalCoordinate(value: unknown, minimum: number, maximum: number): number | null {
  return typeof value === "number" && Number.isFinite(value) && value >= minimum && value <= maximum
    ? value
    : null;
}

function stringArray(value: unknown): readonly string[] {
  return Array.isArray(value)
    ? value.filter((entry): entry is string => typeof entry === "string" && entry.length > 0)
    : [];
}

function sourceIds(record: Record<string, unknown>): readonly string[] {
  const ids = stringArray(record.source_ids);
  if (ids.length > 0) {
    return ids;
  }
  const sourceKey = optionalString(record, "source_key");
  return sourceKey === null ? [] : [sourceKey];
}

function optionalEventId(value: unknown): string | null {
  const normalized = typeof value === "number" && Number.isSafeInteger(value)
    ? String(value)
    : typeof value === "string"
      ? value
      : "";
  if (/^\d{1,19}$/.test(normalized)) {
    return normalized;
  }
  return null;
}

function requireEventId(value: unknown): string {
  const eventId = optionalEventId(value);
  if (eventId === null) {
    throw new PlanningApiError(502, "invalid_event_data");
  }
  return eventId;
}

function safeTraceId(value: string | null): string | null {
  return value !== null && /^[0-9a-f]{32}$/.test(value) ? value : null;
}

function safeHttpUrl(value: string | null): string | null {
  if (value === null) {
    return null;
  }
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:" ? url.toString() : null;
  } catch {
    return null;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
