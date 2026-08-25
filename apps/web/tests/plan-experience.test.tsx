import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PlanningApiError } from "@/features/plans/api";
import { PlanExperience } from "@/features/plans/plan-experience";
import type {
  PlanningEvent,
  ProgressEventHandlers,
  ProgressSubscriber,
} from "@/features/plans/types";

import { planSummary, planningApiStub, planningJob, planVersion } from "./plan-fixtures";

beforeEach(() => {
  window.sessionStorage.clear();
});

afterEach(() => {
  cleanup();
});

describe("PlanExperience", () => {
  it("prefers the authoritative plan job over a stale bootstrap job", async () => {
    const getJob = vi.fn(async (jobId: string) => planningJob({ id: jobId }));
    const subscribe = vi.fn<ProgressSubscriber>(() => ({ close: vi.fn() }));

    render(
      <PlanExperience
        api={planningApiStub({
          getJob,
          getPlan: async () => planSummary({ currentJobId: "job-authoritative" }),
        })}
        initialJobId="job-stale-bootstrap"
        planId="plan-1"
        subscribe={subscribe}
      />,
    );

    await screen.findByText("正在编排每日行程");
    expect(getJob).toHaveBeenCalledWith("job-authoritative");
    expect(getJob).not.toHaveBeenCalledWith("job-stale-bootstrap");
    expect(subscribe).toHaveBeenCalledWith("job-authoritative", "4", expect.any(Object));
  });

  it("rejects a job response belonging to a different plan", async () => {
    render(
      <PlanExperience
        api={planningApiStub({
          getJob: async () => planningJob({ planId: "plan-other" }),
        })}
        initialJobId="job-1"
        planId="plan-1"
      />,
    );

    expect((await screen.findByRole("alert")).textContent).toContain("暂时无法读取旅行计划");
  });

  it("restores a running job cursor, consumes progress, and publishes the ready version", async () => {
    window.sessionStorage.setItem("ai-travel-planner.job.job-1.last-event-id", "8");
    let handlers: ProgressEventHandlers | null = null;
    const subscribe = vi.fn<ProgressSubscriber>((_jobId, _cursor, nextHandlers) => {
      handlers = nextHandlers;
      return { close: vi.fn() };
    });
    const getJob = vi
      .fn()
      .mockResolvedValueOnce(planningJob())
      .mockResolvedValueOnce(planningJob({
        finishedAt: "2026-08-25T00:00:05Z",
        progress: 100,
        status: "succeeded",
      }));
    const api = planningApiStub({
      getJob,
      getPlan: vi
        .fn()
        .mockResolvedValueOnce(planSummary())
        .mockResolvedValueOnce(planSummary({ currentVersionNo: 1, status: "ready" })),
      getPlanVersion: vi.fn(async () => planVersion({ days: [] })),
    });

    render(
      <PlanExperience
        api={api}
        initialJobId="job-1"
        planId="plan-1"
        subscribe={subscribe}
      />,
    );

    expect(screen.getByText("正在恢复规划状态…")).toBeTruthy();
    await screen.findByText("正在编排每日行程");
    expect(subscribe).toHaveBeenCalledWith("job-1", "8", expect.any(Object));

    act(() => {
      handlers?.onOpen();
      handlers?.onEvent(event({ id: "9", progress: 75, stage: "critique" }));
    });
    await screen.findByText("正在检查计划质量");
    expect(screen.getByText(/实时进度已连接 · 75%/)).toBeTruthy();

    act(() => {
      handlers?.onEvent(event({ id: "10", progress: 100, stage: "publish", status: "succeeded" }));
    });
    await screen.findByRole("heading", { name: "你的旅行计划" });
    expect(window.sessionStorage.getItem("ai-travel-planner.job.job-1.last-event-id")).toBe("10");
  });

  it("falls back to an immediate status poll when SSE fails", async () => {
    let handlers: ProgressEventHandlers | null = null;
    const getJob = vi
      .fn()
      .mockResolvedValueOnce(planningJob())
      .mockResolvedValueOnce(planningJob({ progress: 55, stage: "budget" }));
    const subscribe: ProgressSubscriber = (_jobId, _cursor, nextHandlers) => {
      handlers = nextHandlers;
      return { close: vi.fn() };
    };
    render(
      <PlanExperience
        api={planningApiStub({ getJob })}
        initialJobId="job-1"
        planId="plan-1"
        pollIntervalMs={60_000}
        subscribe={subscribe}
      />,
    );
    await screen.findByText("正在编排每日行程");

    act(() => handlers?.onError());

    await screen.findByText("正在重算预算");
    expect(screen.getByText(/已切换状态轮询 · 55%/)).toBeTruthy();
    expect(getJob).toHaveBeenCalledTimes(2);
  });

  it("keeps polling single-flight and ignores an old active response after terminal state", async () => {
    let handlers: ProgressEventHandlers | null = null;
    let getJobCalls = 0;
    let resolveOldPoll: ((job: ReturnType<typeof planningJob>) => void) | null = null;
    const oldPoll = new Promise<ReturnType<typeof planningJob>>((resolve) => {
      resolveOldPoll = resolve;
    });
    const getJob = vi.fn(async () => {
      getJobCalls += 1;
      if (getJobCalls === 1) {
        return planningJob();
      }
      if (getJobCalls === 2) {
        return oldPoll;
      }
      return planningJob({
        finishedAt: "2026-08-25T00:00:05Z",
        progress: 100,
        status: "succeeded",
      });
    });
    const api = planningApiStub({
      getJob,
      getPlan: vi
        .fn()
        .mockResolvedValueOnce(planSummary())
        .mockResolvedValueOnce(planSummary({ currentVersionNo: 1, status: "ready" })),
      getPlanVersion: vi.fn(async () => planVersion({ days: [] })),
    });
    const subscribe: ProgressSubscriber = (_jobId, _cursor, nextHandlers) => {
      handlers = nextHandlers;
      return { close: vi.fn() };
    };

    render(
      <PlanExperience
        api={api}
        initialJobId="job-1"
        planId="plan-1"
        pollIntervalMs={60_000}
        subscribe={subscribe}
      />,
    );
    await screen.findByText("正在编排每日行程");

    act(() => {
      handlers?.onError();
      handlers?.onError();
    });
    await waitFor(() => expect(getJob).toHaveBeenCalledTimes(2));

    act(() => {
      handlers?.onEvent(event({
        id: "10",
        progress: 100,
        stage: "publish",
        status: "succeeded",
      }));
    });
    await screen.findByRole("heading", { name: "你的旅行计划" });

    await act(async () => {
      resolveOldPoll?.(planningJob({ progress: 12, stage: "requirements" }));
      await oldPoll;
    });
    expect(screen.getByRole("heading", { name: "你的旅行计划" })).toBeTruthy();
    expect(screen.queryByText("正在理解旅行需求")).toBeNull();
  });

  it("maps authoritative needs-input codes without persisting free text", async () => {
    const api = planningApiStub({
      getJob: async () => planningJob({
        latestEventPayload: {
          question_codes: ["confirm_destination"],
        },
        status: "needs_input",
      }),
    });

    render(<PlanExperience api={api} initialJobId="job-1" planId="plan-1" />);

    await screen.findByRole("heading", { name: "规划在歧义处安全暂停" });
    expect(screen.getByText("请确认唯一的目的地城市或地区后重新提交规划。")).toBeTruthy();
    expect([...Array(window.sessionStorage.length).keys()].map((index) =>
      window.sessionStorage.key(index))).not.toContain("ai-travel-planner.job.job-1.questions");
  });

  it("renders plan-level needs-input even when a job reference is unavailable", async () => {
    const api = planningApiStub({
      getPlan: async () => planSummary({ currentJobId: null, status: "needs_input" }),
    });
    render(<PlanExperience api={api} initialJobId={null} planId="plan-1" />);

    await screen.findByRole("heading", { name: "规划在歧义处安全暂停" });
  });

  it.each([
    ["compose", "正在编排每日行程"],
    ["optimize", "正在优化路线"],
    ["budget", "正在重算预算"],
    ["critique", "正在检查计划质量"],
    ["publish", "正在发布有效版本"],
  ])("labels backend stage %s", async (stage, label) => {
    render(
      <PlanExperience
        api={planningApiStub({ getJob: async () => planningJob({ stage }) })}
        initialJobId="job-1"
        planId="plan-1"
        subscribe={() => ({ close: vi.fn() })}
      />,
    );

    await screen.findByText(label);
  });

  it.each([
    ["failed", "本次规划未能完成"],
    ["cancelled", "规划已取消"],
  ] as const)("shows the %s terminal page", async (status, heading) => {
    render(
      <PlanExperience
        api={planningApiStub({ getJob: async () => planningJob({ status }) })}
        initialJobId="job-1"
        planId="plan-1"
      />,
    );

    await screen.findByRole("heading", { name: heading });
  });

  it("shows empty and safe API error states", async () => {
    const view = render(
      <PlanExperience
        api={planningApiStub({
          getPlan: async () => planSummary({ currentJobId: null, status: "archived" }),
        })}
        initialJobId={null}
        planId="plan-1"
      />,
    );
    await screen.findByRole("heading", { name: "还没有可展示的行程版本" });

    view.unmount();
    render(
      <PlanExperience
        api={planningApiStub({
          getPlan: async () => {
            throw new PlanningApiError(503, "private_backend_detail", "a".repeat(32));
          },
        })}
        initialJobId={null}
        planId="plan-1"
      />,
    );
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("暂时无法读取旅行计划");
    expect(alert.textContent).not.toContain("private_backend_detail");
  });

  it("requests cancellation without hiding a non-terminal job", async () => {
    const cancelJob = vi.fn(async () => planningJob({ cancelRequested: true }));
    render(
      <PlanExperience
        api={planningApiStub({ cancelJob })}
        initialJobId="job-1"
        planId="plan-1"
        subscribe={() => ({ close: vi.fn() })}
      />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "取消规划" }));

    await waitFor(() => expect(cancelJob).toHaveBeenCalledWith("job-1"));
    expect(screen.getByRole("button", { name: "正在取消…" }).hasAttribute("disabled")).toBe(true);
  });
});

function event(overrides: Partial<PlanningEvent> = {}): PlanningEvent {
  return {
    createdAt: "2026-08-25T00:00:03Z",
    id: "5",
    payload: {},
    progress: 50,
    stage: "compose",
    status: "running",
    type: "job.progress",
    ...overrides,
  };
}
