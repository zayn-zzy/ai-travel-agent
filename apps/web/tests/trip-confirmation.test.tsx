import type { ProblemDetails, TripResponse } from "@ai-travel/api-client";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  createEmptyTripDraft,
  saveTripDraft,
} from "@/features/trips/requirements/draft";
import { TripConfirmation } from "@/features/trips/requirements/trip-confirmation";
import { TripRequirementsForm } from "@/features/trips/requirements/trip-requirements-form";
import { TripDraftProvider } from "@/features/trips/requirements/trip-draft-provider";
import type {
  PlanStarter,
  TripSubmitter,
} from "@/features/trips/requirements/submit-trip";

const navigation = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));

vi.mock("next/navigation", () => ({
  useRouter: () => navigation,
}));

vi.mock("@/features/trips/requirements/submit-trip", () => ({
  startPlanWithSameOrigin: vi.fn(async () => {
    throw new Error("not configured in test");
  }),
  submitTripWithGeneratedClient: vi.fn(async () => ({ kind: "network_error" as const })),
}));

describe("TripConfirmation", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    navigation.push.mockClear();
    navigation.replace.mockClear();
  });

  it("shows the budget scope, pending facts, and responsive layout", async () => {
    saveTripDraft(validDraft());
    renderConfirmation(vi.fn<TripSubmitter>(async () => ({ kind: "network_error" })));

    await screen.findByRole("heading", { name: "请确认规划边界与待补充信息" });
    expect(screen.getByText(/立即创建可刷新恢复的异步规划任务/)).toBeTruthy();
    expect(screen.getByText(/不含往返目的地的大交通/)).toBeTruthy();
    expect(screen.getByText(/目的地尚未匹配标准地点/)).toBeTruthy();
    const grid = screen.getByTestId("responsive-confirmation-grid");
    expect(grid.className).toContain("grid-cols-1");
    expect(grid.className).toContain("lg:grid-cols-");
  });

  it("saves the trip, starts planning, and navigates to the resumable plan page", async () => {
    const draft = validDraft();
    saveTripDraft(draft);
    const party = draft.party.map((participant, index) => ({
      ...participant,
      id: `11111111-1111-4111-8111-${String(index + 2).padStart(12, "0")}`,
    }));
    const preferences = draft.preferences.map((preference, index) => ({
      ...preference,
      id: `11111111-1111-4111-8111-${String(index + 20).padStart(12, "0")}`,
    }));
    const trip: TripResponse = {
      id: "11111111-1111-4111-8111-111111111111",
      title: draft.title,
      destination: draft.destination,
      destination_place_id: draft.destination_place_id,
      start_date: draft.start_date,
      end_date: draft.end_date,
      budget: { ...draft.budget },
      party,
      preferences,
      pace: draft.pace,
      timezone: draft.timezone,
      special_requirements: draft.special_requirements,
      status: "draft",
      party_size: 2,
      revision: 1,
      created_at: "2026-08-24T00:00:00Z",
      updated_at: "2026-08-24T00:00:00Z",
    };
    const submitter = vi.fn<TripSubmitter>(async () => ({ kind: "success", trip }));
    const starter = vi.fn<PlanStarter>(async () => planStartResult());
    renderConfirmation(submitter, starter);

    fireEvent.click(await screen.findByRole("button", { name: "确认需求并开始规划" }));

    await waitFor(() => {
      expect(navigation.push).toHaveBeenCalledWith("/plans/plan-1?job=job-1");
    });
    expect(submitter).toHaveBeenCalledTimes(1);
    expect(starter).toHaveBeenCalledWith(
      "11111111-1111-4111-8111-111111111111",
      expect.stringMatching(/^[A-Za-z0-9._:-]+$/),
    );
    expect(window.sessionStorage.getItem("ai-travel-planner.trip-draft.v1")).toBeNull();
  });

  it("retries plan startup with the same trip and idempotency key", async () => {
    const draft = validDraft();
    saveTripDraft(draft);
    const trip = {
      id: "11111111-1111-4111-8111-111111111111",
      title: draft.title,
      destination: draft.destination,
      destination_place_id: draft.destination_place_id,
      start_date: draft.start_date,
      end_date: draft.end_date,
      budget: { ...draft.budget },
      party: [],
      preferences: [],
      pace: draft.pace,
      timezone: draft.timezone,
      special_requirements: draft.special_requirements,
      status: "draft" as const,
      party_size: 0,
      revision: 1,
      created_at: "2026-08-24T00:00:00Z",
      updated_at: "2026-08-24T00:00:00Z",
    };
    const submitter = vi.fn<TripSubmitter>(async () => ({ kind: "success", trip }));
    const starter = vi
      .fn<PlanStarter>()
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValueOnce(planStartResult());
    renderConfirmation(submitter, starter);

    fireEvent.click(await screen.findByRole("button", { name: "确认需求并开始规划" }));
    await screen.findByRole("button", { name: "重新启动规划" });
    fireEvent.click(screen.getByRole("button", { name: "重新启动规划" }));

    await waitFor(() => expect(navigation.push).toHaveBeenCalledWith("/plans/plan-1?job=job-1"));
    expect(submitter).toHaveBeenCalledTimes(1);
    expect(starter).toHaveBeenCalledTimes(2);
    expect(starter.mock.calls[0]?.[1]).toBe(starter.mock.calls[1]?.[1]);
  });

  it("normalizes server field errors to the same accessible summary", async () => {
    saveTripDraft(validDraft());
    const problem = validationProblem();
    const submitter = vi.fn<TripSubmitter>(async () => ({ kind: "problem", problem }));
    renderConfirmation(submitter);

    fireEvent.click(await screen.findByRole("button", { name: "确认需求并开始规划" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("提交内容未通过服务端校验");
    expect(alert.textContent).toContain(problem.trace_id);
    expect(alert.textContent).not.toContain(problem.detail);
  });

  it("preserves the draft and offers a full-page login after a 401", async () => {
    saveTripDraft(validDraft());
    const problem: ProblemDetails = {
      ...validationProblem(),
      type: "urn:ai-travel-planner:problem:http_401",
      title: "Unauthorized",
      status: 401,
      detail: "Unauthorized",
      code: "http_401",
      errors: null,
    };
    renderConfirmation(async () => ({ kind: "problem", problem }));

    fireEvent.click(await screen.findByRole("button", { name: "确认需求并开始规划" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("登录状态已失效");
    const login = screen.getByRole("link", { name: "重新登录" });
    expect(login.tagName).toBe("A");
    expect(login.getAttribute("href")).toBe("/api/auth/login");
    expect(window.sessionStorage.getItem("ai-travel-planner.trip-draft.v1")).toContain(
      "京都，日本",
    );
  });

  it("uses the real edit link and keeps the selected draft when returning to the form", async () => {
    saveTripDraft(validDraft());
    const view = render(
      <TripDraftProvider>
        <TripConfirmation submitTrip={async () => ({ kind: "network_error" })} />
      </TripDraftProvider>,
    );

    await screen.findByText("京都，日本");
    const editLink = screen.getByRole("link", { name: "编辑目的地与日期" });
    expect(editLink.getAttribute("href")).toBe("/trips/new");
    fireEvent.click(editLink);
    view.rerender(
      <TripDraftProvider>
        <TripRequirementsForm />
      </TripDraftProvider>,
    );

    const destination = await screen.findByLabelText("目的地");
    expect((destination as HTMLInputElement).value).toBe("京都，日本");
    await waitFor(() => {
      expect(window.sessionStorage.getItem("ai-travel-planner.trip-draft.v1")).toContain(
        "京都，日本",
      );
    });
  });

  it("clears the draft and replaces confirmation with a fresh form", async () => {
    saveTripDraft(validDraft());
    const view = renderConfirmation(async () => ({ kind: "network_error" }));

    fireEvent.click(await screen.findByRole("button", { name: "清空并重新填写" }));

    expect(navigation.replace).toHaveBeenCalledWith("/trips/new");
    view.rerender(
      <TripDraftProvider>
        <TripRequirementsForm />
      </TripDraftProvider>,
    );
    expect((await screen.findByLabelText("目的地") as HTMLInputElement).value).toBe("");
  });
});

function renderConfirmation(
  submitTrip: TripSubmitter,
  startPlanning: PlanStarter = async () => planStartResult(),
) {
  return render(
    <TripDraftProvider>
      <TripConfirmation startPlanning={startPlanning} submitTrip={submitTrip} />
    </TripDraftProvider>,
  );
}

function planStartResult() {
  return {
    eventsUrl: "/api/v1/jobs/job-1/events",
    jobId: "job-1",
    planId: "plan-1",
    replayed: false,
    status: "queued" as const,
  };
}

function validDraft() {
  const draft = createEmptyTripDraft();
  draft.title = "京都文化之旅";
  draft.destination = "京都，日本";
  draft.start_date = "2026-10-10";
  draft.end_date = "2026-10-13";
  draft.budget.amount_minor = 300000;
  draft.preferences = [
    {
      category: "culture",
      value: "temples",
      weight: 0.9,
      hard_constraint: false,
    },
  ];
  return draft;
}

function validationProblem(): ProblemDetails {
  return {
    type: "urn:ai-travel-planner:problem:request_validation_error",
    title: "Request validation failed",
    status: 422,
    detail: "private server validator detail",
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
  };
}
