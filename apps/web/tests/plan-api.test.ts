import { afterEach, describe, expect, it, vi } from "vitest";

import { planningApi, startPlan } from "@/features/plans/api";
import type { PlanningApiError } from "@/features/plans/api";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("planning browser API adapters", () => {
  it("normalizes latest-event questions and provider_place_id from snake-case responses", async () => {
    const fetchMock = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(Response.json({
        attempt_count: 1,
        cancel_requested: false,
        created_at: "2026-08-25T00:00:00Z",
        error_code: null,
        finished_at: "2026-08-25T00:00:03Z",
        id: "job-1",
        latest_event: {
          id: 12,
          payload: { question_codes: ["confirm_destination"] },
        },
        latest_event_id: 12,
        max_attempts: 3,
        plan_id: "plan-1",
        progress: 100,
        stage: "critique",
        started_at: "2026-08-25T00:00:01Z",
        status: "needs_input",
        type: "generate_plan",
      }))
      .mockResolvedValueOnce(Response.json({
        currency: "JPY",
        budget_status: "at_risk",
        cost_items: [{
          category: "tickets",
          confidence: "high",
          currency: "JPY",
          day_id: "day-1",
          description: "门票",
          id: "cost-1",
          itinerary_item_id: "item-1",
          lower_minor: 800,
          pricing_basis: "per_occurrence",
          quantity: 1,
          source_id: null,
          upper_minor: 1000,
        }],
        days: [{
          id: "day-1",
          items: [{
            id: "item-1",
            kind: "place",
            coordinates: { latitude: 35, longitude: 135 },
            name: "京都站",
            provider_place_id: "google-place-id",
            sequence: 1,
          }],
          local_date: "2026-10-10",
          ordinal: 1,
          weather: {
            condition: "多云",
            kind: "climate_normal",
            precipitation_probability_percent: 25,
            source_key: "weather-source",
            temperature_max_celsius: 24,
            temperature_min_celsius: 16,
            unavailable_reason: null,
          },
          warnings: [],
        }],
        id: "version-1",
        plan_id: "plan-1",
        sources: [],
        total_cost_lower_minor: 800,
        total_cost_upper_minor: 1000,
        timezone: "Asia/Tokyo",
        version_no: 1,
        warnings: [],
      }));
    vi.stubGlobal("fetch", fetchMock);

    const job = await planningApi.getJob("job-1");
    const version = await planningApi.getPlanVersion("plan-1", 1);

    expect(job.latestEventId).toBe("12");
    expect(job.latestEventPayload.question_codes).toEqual(["confirm_destination"]);
    expect(version.days[0]?.items[0]?.providerReferenceId).toBe("google-place-id");
    expect(version.days[0]?.items[0]?.latitude).toBe(35);
    expect(version.days[0]?.weather).toMatchObject({
      kind: "climate_estimate",
      precipitationProbability: 25,
      sourceIds: ["weather-source"],
      temperatureMaxC: 24,
      temperatureMinC: 16,
    });
    expect(version.costItems[0]).toMatchObject({
      amountMaxMinor: 1000,
      amountMinMinor: 800,
      label: "门票",
      quantity: 1,
    });
    expect(version.budget).toMatchObject({
      currency: "JPY",
      status: "at_risk",
      totalMaxMinor: 1000,
      totalMinMinor: 800,
    });
    expect(version.timezone).toBe("Asia/Tokyo");
  });

  it("starts planning with a stable idempotency header", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () => Response.json({
      events_url: "/api/v1/jobs/job-1/events",
      job_id: "job-1",
      plan_id: "plan-1",
      replayed: false,
      status: "queued",
    }, { status: 202 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(startPlan("trip-1", "idem-key-1")).resolves.toMatchObject({
      jobId: "job-1",
      planId: "plan-1",
      status: "queued",
    });
    const [, init] = fetchMock.mock.calls[0] ?? [];
    expect(new Headers(init?.headers).get("idempotency-key")).toBe("idem-key-1");
  });

  it("rejects unknown plan statuses as an invalid upstream contract", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(async () => Response.json({
      created_at: "2026-08-25T00:00:00Z",
      current_job_id: null,
      current_version_no: null,
      id: "plan-1",
      status: "mystery",
      trip_id: "trip-1",
      trip_revision: 1,
      updated_at: "2026-08-25T00:00:00Z",
    })));

    await expect(planningApi.getPlan("plan-1")).rejects.toMatchObject({
      code: "invalid_api_response",
      status: 502,
    } satisfies Partial<PlanningApiError>);
  });

  it("accepts the explicit needs-input plan lifecycle state", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(async () => Response.json({
      created_at: "2026-08-25T00:00:00Z",
      current_job_id: "job-1",
      current_version_no: null,
      id: "plan-1",
      status: "needs_input",
      trip_id: "trip-1",
      trip_revision: 1,
      updated_at: "2026-08-25T00:00:00Z",
    })));

    await expect(planningApi.getPlan("plan-1")).resolves.toMatchObject({ status: "needs_input" });
  });

  it("rejects a version without a valid persisted IANA timezone", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(async () => Response.json({
      cost_items: [],
      days: [],
      id: "version-1",
      plan_id: "plan-1",
      sources: [],
      timezone: "Mars/Olympus_Mons",
      version_no: 1,
      warnings: [],
    })));

    await expect(planningApi.getPlanVersion("plan-1", 1)).rejects.toMatchObject({
      code: "invalid_api_response",
      status: 502,
    } satisfies Partial<PlanningApiError>);
  });
});
