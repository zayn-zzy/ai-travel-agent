import type {
  PlanSummary,
  PlanVersion,
  PlanningApi,
  PlanningJob,
} from "@/features/plans/types";

export function planningJob(
  overrides: Partial<PlanningJob> = {},
): PlanningJob {
  return {
    attemptCount: 1,
    cancelRequested: false,
    createdAt: "2026-08-25T00:00:00Z",
    errorCode: null,
    finishedAt: null,
    id: "job-1",
    latestEventId: "4",
    latestEventPayload: {},
    maxAttempts: 3,
    planId: "plan-1",
    progress: 25,
    stage: "compose",
    startedAt: "2026-08-25T00:00:01Z",
    status: "running",
    type: "generate_plan",
    ...overrides,
  };
}

export function planSummary(overrides: Partial<PlanSummary> = {}): PlanSummary {
  return {
    createdAt: "2026-08-25T00:00:00Z",
    currentJobId: "job-1",
    currentVersionNo: null,
    id: "plan-1",
    status: "generating",
    tripId: "trip-1",
    tripRevision: 1,
    updatedAt: "2026-08-25T00:00:01Z",
    ...overrides,
  };
}

export function planVersion(overrides: Partial<PlanVersion> = {}): PlanVersion {
  return {
    budget: {
      currency: "JPY",
      status: "within",
      totalMaxMinor: 18_000,
      totalMinMinor: 15_000,
    },
    costItems: [
      {
        amountMaxMinor: 18_000,
        amountMinMinor: 15_000,
        category: "门票",
        confidence: "deterministic",
        currency: "JPY",
        dayId: "day-1",
        id: "cost-1",
        itineraryItemId: "item-1",
        label: "景点门票",
        pricingBasis: "per_occurrence",
        quantity: 1,
        sourceId: "source-1",
      },
    ],
    days: [
      {
        id: "day-1",
        items: [
          {
            durationMinutes: 90,
            endAt: "2026-10-10T10:30:00+09:00",
            id: "item-1",
            kind: "景点",
            latitude: 35.0394,
            longitude: 135.7292,
            name: "金阁寺",
            notes: "请提前核对营业时间",
            placeId: "place-1",
            providerReferenceId: "provider-1",
            sequence: 1,
            sourceIds: ["source-1"],
            startAt: "2026-10-10T09:00:00+09:00",
            transportMode: "transit",
            travelMinutes: 10,
          },
          {
            durationMinutes: 60,
            endAt: "2026-10-10T12:30:00+09:00",
            id: "item-2",
            kind: "餐饮",
            latitude: 35.0116,
            longitude: 135.7681,
            name: "午餐",
            notes: null,
            placeId: null,
            providerReferenceId: null,
            sequence: 2,
            sourceIds: [],
            startAt: "2026-10-10T11:30:00+09:00",
            transportMode: "transit",
            travelMinutes: 25,
          },
        ],
        localDate: "2026-10-10",
        notes: "文化主题日",
        ordinal: 1,
        theme: "京都文化",
        weather: {
          condition: "历史同期多云",
          kind: "climate_estimate",
          precipitationProbability: 30,
          sourceIds: ["source-1"],
          temperatureMaxC: 23,
          temperatureMinC: 15,
          warning: "日期超出预报范围",
        },
        warnings: [{ code: "opening_hours", message: "请复核营业时间", severity: "warning" }],
      },
    ],
    id: "version-1",
    planId: "plan-1",
    sources: [
      {
        attributions: [{ text: "Google Maps", url: "https://maps.google.com/" }],
        expiresAt: "2026-10-09T00:00:00Z",
        id: "source-1",
        provider: "Google Maps",
        retrievedAt: "2026-08-25T00:00:00Z",
        url: "https://maps.google.com/",
      },
    ],
    summary: "按步行与公共交通串联主要地点。",
    timezone: "Asia/Tokyo",
    versionNo: 1,
    warnings: [{ code: "weather_range", message: "远期天气仅供参考", severity: "warning" }],
    ...overrides,
  };
}

export function planningApiStub(overrides: Partial<PlanningApi> = {}): PlanningApi {
  return {
    cancelJob: async () => planningJob({ status: "cancelled" }),
    getJob: async () => planningJob(),
    getPlan: async () => planSummary(),
    getPlanVersion: async () => planVersion(),
    ...overrides,
  };
}
