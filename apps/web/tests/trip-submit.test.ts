import { beforeEach, describe, expect, it, vi } from "vitest";

import { createEmptyTripDraft } from "@/features/trips/requirements/draft";
import { submitTripWithGeneratedClient } from "@/features/trips/requirements/submit-trip";

const clientPost = vi.hoisted(() => vi.fn());

vi.mock("@ai-travel/api-client", () => ({
  createTravelPlannerClient: () => ({ POST: clientPost }),
}));

describe("generated Trip client submission", () => {
  beforeEach(() => {
    clientPost.mockReset();
  });

  it("normalizes the draft and submits only the generated TripCreate body", async () => {
    clientPost.mockResolvedValue({
      data: { id: "11111111-1111-4111-8111-111111111111", status: "draft" },
    });
    const draft = validDraft();
    draft.title = "  京都文化之旅  ";
    draft.party[0]!.mobility_profile = "";

    const result = await submitTripWithGeneratedClient(draft);

    expect(result.kind).toBe("success");
    expect(clientPost).toHaveBeenCalledWith("/api/v1/trips", {
      body: expect.objectContaining({
        destination: "京都，日本",
        party: [expect.objectContaining({ mobility_profile: "standard" })],
        title: "京都文化之旅",
      }),
    });
  });

  it("accepts a well-formed sanitized problem and rejects malformed issue arrays", async () => {
    const problem = {
      type: "urn:ai-travel-planner:problem:request_validation_error",
      title: "Request validation failed",
      status: 422,
      detail: "One or more request values are invalid.",
      instance: "/api/v1/trips",
      code: "request_validation_error",
      request_id: "request-123",
      trace_id: "0123456789abcdef0123456789abcdef",
      errors: [{ location: ["body"], message: "Invalid value.", error_type: "invalid_value" }],
    };
    clientPost.mockResolvedValueOnce({ error: problem });

    await expect(submitTripWithGeneratedClient(validDraft())).resolves.toEqual({
      kind: "problem",
      problem,
    });

    clientPost.mockResolvedValueOnce({ error: { ...problem, errors: [{}] } });
    await expect(submitTripWithGeneratedClient(validDraft())).resolves.toEqual({
      kind: "network_error",
    });
  });
});

function validDraft() {
  const draft = createEmptyTripDraft();
  draft.destination = "京都，日本";
  draft.start_date = "2026-10-10";
  draft.end_date = "2026-10-13";
  draft.budget.amount_minor = 300_000;
  return draft;
}
