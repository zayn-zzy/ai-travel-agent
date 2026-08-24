import type { ProblemDetails } from "@ai-travel/api-client";
import { describe, expect, it } from "vitest";

import { createEmptyTripDraft } from "@/features/trips/requirements/draft";
import {
  problemDetailsToFormErrors,
  validateTripStep,
} from "@/features/trips/requirements/validation";

describe("trip requirement validation", () => {
  it("keeps sanitized server validation at form level instead of inventing field paths", () => {
    const clientErrors = validateTripStep(createEmptyTripDraft(), "basics");
    const problem = {
      type: "urn:ai-travel-planner:problem:request_validation_error",
      title: "Request validation failed",
      status: 422,
      detail: "One or more request values are invalid.",
      instance: "/api/v1/trips",
      code: "request_validation_error",
      request_id: "request-123",
      trace_id: "0123456789abcdef0123456789abcdef",
      errors: [
        {
          location: ["body"],
          message: "Field is required.",
          error_type: "missing",
        },
      ],
    } satisfies ProblemDetails;

    const serverErrors = problemDetailsToFormErrors(problem);

    expect(clientErrors.destination).toBe("请填写目的地。");
    expect(serverErrors.destination).toBeUndefined();
    expect(serverErrors.form).toContain("服务端校验");
  });

  it("rejects inverted dates and an untouched budget before submission", () => {
    const draft = createEmptyTripDraft();
    draft.destination = "京都，日本";
    draft.start_date = "2026-10-13";
    draft.end_date = "2026-10-10";

    expect(validateTripStep(draft, "basics").dates).toContain("先后有序");
    expect(validateTripStep(draft, "budget").budget).toContain("10 万亿");
  });

  it("mirrors the API duration, party, preference, and amount constraints", () => {
    const draft = createEmptyTripDraft();
    draft.destination = "京都，日本";
    draft.start_date = "2026-10-01";
    draft.end_date = "2026-11-01";
    draft.budget.amount_minor = 10_000_000_000_001;
    draft.party = [
      { age_group: "adult", mobility_profile: "", count: 10 },
      { age_group: "adult", mobility_profile: "STANDARD", count: 11 },
    ];
    draft.preferences = [
      { category: "Culture", value: "Temple", weight: 1, hard_constraint: false },
      { category: "culture", value: "temple", weight: Number.NaN, hard_constraint: true },
    ];

    expect(validateTripStep(draft, "basics").dates).toContain("31 个自然日");
    expect(validateTripStep(draft, "budget")).toMatchObject({
      budget: expect.any(String),
      party: expect.any(String),
    });
    expect(validateTripStep(draft, "preferences").preferences).toContain("偏好须唯一");
  });

  it("accepts the API boundary of a 31-day trip, zero budget, and 20 travelers", () => {
    const draft = createEmptyTripDraft();
    draft.destination = "北海道，日本";
    draft.start_date = "2026-10-01";
    draft.end_date = "2026-10-31";
    draft.budget.amount_minor = 0;
    draft.party = [
      { age_group: "adult", mobility_profile: "standard", count: 19 },
      { age_group: "child", mobility_profile: "standard", count: 1 },
    ];

    expect(validateTripStep(draft, "basics")).toEqual({});
    expect(validateTripStep(draft, "budget")).toEqual({});
  });

  it("rejects preference precision that NUMERIC(3,2) cannot preserve", () => {
    const draft = createEmptyTripDraft();
    draft.preferences = [
      { category: "culture", value: "temples", weight: 0.005, hard_constraint: false },
    ];

    expect(validateTripStep(draft, "preferences").preferences).toBeDefined();

    draft.preferences[0]!.weight = 0.01;
    expect(validateTripStep(draft, "preferences")).toEqual({});

    draft.preferences[0]!.weight = 0.1 + 0.2;
    expect(validateTripStep(draft, "preferences").preferences).toBeDefined();
  });
});
