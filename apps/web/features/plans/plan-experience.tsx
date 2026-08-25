"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { planningApi, PlanningApiError, subscribeToPlanningProgress } from "./api";
import type { GoogleMapsLoader } from "./google-maps";
import { PlanResults } from "./plan-results";
import type {
  PlanSummary,
  PlanVersion,
  PlanningApi,
  PlanningEvent,
  PlanningJob,
  ProgressSubscriber,
} from "./types";

type PlanExperienceProps = Readonly<{
  api?: PlanningApi;
  initialJobId: string | null;
  mapLoader?: GoogleMapsLoader;
  planId: string;
  pollIntervalMs?: number;
  subscribe?: ProgressSubscriber;
}>;

type ConnectionState = "connecting" | "live" | "polling";

type ViewState =
  | Readonly<{ kind: "loading" }>
  | Readonly<{
      cancelRequested: boolean;
      connection: ConnectionState;
      jobId: string | null;
      kind: "queued" | "running";
      progress: number;
      stage: string;
    }>
  | Readonly<{ kind: "ready"; plan: PlanSummary; version: PlanVersion }>
  | Readonly<{ kind: "empty"; tripId: string | null }>
  | Readonly<{
      errorCode: string | null;
      jobId: string | null;
      kind: "failed" | "cancelled";
      tripId: string | null;
    }>
  | Readonly<{
      jobId: string | null;
      kind: "needs_input";
      questions: readonly string[];
      tripId: string | null;
    }>
  | Readonly<{ kind: "error"; status: number; traceId: string | null }>;

const ACTIVE_JOB_STATUSES = new Set(["queued", "running"]);
const QUESTION_MESSAGES: Readonly<Record<string, string>> = {
  confirm_destination: "请确认唯一的目的地城市或地区后重新提交规划。",
};
const UNKNOWN_QUESTION_MESSAGE = "有一项旅行需求需要确认，请返回需求页面核对后重新规划。";

export function PlanExperience({
  api = planningApi,
  initialJobId,
  mapLoader,
  planId,
  pollIntervalMs = 3_000,
  subscribe = subscribeToPlanningProgress,
}: PlanExperienceProps) {
  const [state, setState] = useState<ViewState>({ kind: "loading" });
  const [reloadKey, setReloadKey] = useState(0);
  const [cancelling, setCancelling] = useState(false);

  useEffect(() => {
    let stopped = false;
    let planSnapshot: PlanSummary | null = null;
    let activeJobId: string | null = null;
    let latestEventId: string | null = null;
    let lifecycleGeneration = 0;
    let terminalLatched = false;
    let subscription: ReturnType<ProgressSubscriber> | null = null;
    let pollTimer: ReturnType<typeof setInterval> | null = null;
    let pollPromise: Promise<void> | null = null;

    const stopPolling = () => {
      if (pollTimer !== null) {
        clearInterval(pollTimer);
        pollTimer = null;
      }
    };
    const stopRealtime = () => {
      subscription?.close();
      subscription = null;
      stopPolling();
    };
    const failSafely = (error: unknown) => {
      if (stopped) {
        return;
      }
      stopRealtime();
      setState({
        kind: "error",
        status: error instanceof PlanningApiError ? error.status : 503,
        traceId: error instanceof PlanningApiError ? error.traceId : null,
      });
    };
    const loadReadyVersion = async (completedJobId: string, expectedGeneration: number) => {
      try {
        const plan = await api.getPlan(planId);
        if (stopped || lifecycleGeneration !== expectedGeneration) {
          return;
        }
        planSnapshot = plan;
        if (plan.currentJobId !== null && plan.currentJobId !== completedJobId) {
          await resumeJob(plan.currentJobId, plan, null);
          return;
        }
        if (plan.currentVersionNo === null) {
          setState({ kind: "empty", tripId: plan.tripId });
          return;
        }
        const version = await api.getPlanVersion(planId, plan.currentVersionNo);
        if (!stopped && lifecycleGeneration === expectedGeneration) {
          setState({ kind: "ready", plan, version });
        }
      } catch (error) {
        if (lifecycleGeneration === expectedGeneration) {
          failSafely(error);
        }
      }
    };
    const applyJob = async (
      job: PlanningJob,
      questions: readonly string[] = [],
      expectedGeneration = lifecycleGeneration,
    ): Promise<"active" | "stale" | "terminal"> => {
      if (
        stopped ||
        lifecycleGeneration !== expectedGeneration ||
        activeJobId !== job.id
      ) {
        return "stale";
      }
      if (planSnapshot === null || job.planId !== planSnapshot.id) {
        throw new PlanningApiError(502, "invalid_api_response");
      }
      if (job.status === "queued" || job.status === "running") {
        if (terminalLatched) {
          return "stale";
        }
        const activeStatus: "queued" | "running" = job.status;
        setState((current) => ({
          cancelRequested: job.cancelRequested,
          connection:
            current.kind === "queued" || current.kind === "running"
              ? current.connection
              : "connecting",
          jobId: job.id,
          kind: activeStatus,
          progress: job.progress,
          stage: job.stage,
        }));
        return "active";
      }

      if (!terminalLatched) {
        terminalLatched = true;
        lifecycleGeneration += 1;
      }
      const settlementGeneration = lifecycleGeneration;
      stopRealtime();
      if (job.status === "succeeded") {
        await loadReadyVersion(job.id, settlementGeneration);
        return "terminal";
      }
      if (job.status === "needs_input") {
        const latestQuestions = questionsFromPayload(job.latestEventPayload);
        const restored = questions.length > 0
          ? questions
          : latestQuestions;
        setState({
          jobId: job.id,
          kind: "needs_input",
          questions: restored,
          tripId: planSnapshot?.tripId ?? null,
        });
        return "terminal";
      }
      setState({
        errorCode: job.errorCode,
        jobId: job.id,
        kind: job.status,
        tripId: planSnapshot?.tripId ?? null,
      });
      return "terminal";
    };
    const pollJob = (jobId: string): Promise<void> => {
      if (pollPromise !== null || terminalLatched || activeJobId !== jobId) {
        return pollPromise ?? Promise.resolve();
      }
      const expectedGeneration = lifecycleGeneration;
      pollPromise = (async () => {
        try {
          const job = await api.getJob(jobId);
          await applyJob(job, [], expectedGeneration);
        } catch (error) {
          if (
            !stopped &&
            lifecycleGeneration === expectedGeneration &&
            !terminalLatched
          ) {
            failSafely(error);
          }
        } finally {
          pollPromise = null;
        }
      })();
      return pollPromise;
    };
    const startPolling = (jobId: string) => {
      if (terminalLatched || activeJobId !== jobId) {
        return;
      }
      setState((current) =>
        (current.kind === "queued" || current.kind === "running") &&
        current.jobId === jobId
          ? { ...current, connection: "polling" }
          : current,
      );
      void pollJob(jobId);
      if (pollTimer === null) {
        pollTimer = setInterval(() => void pollJob(jobId), pollIntervalMs);
      }
    };
    const handleEvent = (jobId: string, event: PlanningEvent) => {
      if (
        stopped ||
        terminalLatched ||
        activeJobId !== jobId ||
        !isNewerEventId(event.id, latestEventId)
      ) {
        return;
      }
      latestEventId = event.id;
      storeProgressEvent(jobId, event);
      const questions = questionsFromEvent(event);
      setState((current) => {
        if (current.kind !== "queued" && current.kind !== "running") {
          return current;
        }
        if (event.status === "queued" || event.status === "running") {
          return {
            ...current,
            kind: event.status,
            progress: event.progress,
            stage: event.stage,
          };
        }
        return current;
      });
      if (!ACTIVE_JOB_STATUSES.has(event.status)) {
        terminalLatched = true;
        lifecycleGeneration += 1;
        const terminalGeneration = lifecycleGeneration;
        stopRealtime();
        void api
          .getJob(jobId)
          .then(async (job) => {
            if (ACTIVE_JOB_STATUSES.has(job.status)) {
              return;
            }
            await applyJob(job, questions, terminalGeneration);
          })
          .catch((error: unknown) => {
            if (!stopped && lifecycleGeneration === terminalGeneration) {
              failSafely(error);
            }
          });
      }
    };
    const openRealtime = (jobId: string, fallbackCursor: string | null) => {
      const storedCursor = restoreLastEventId(jobId);
      latestEventId = storedCursor ?? fallbackCursor;
      const expectedGeneration = lifecycleGeneration;
      try {
        subscription = subscribe(jobId, storedCursor ?? fallbackCursor, {
          onError: () => {
            if (lifecycleGeneration === expectedGeneration) {
              startPolling(jobId);
            }
          },
          onEvent: (event) => handleEvent(jobId, event),
          onOpen: () => {
            if (
              terminalLatched ||
              activeJobId !== jobId ||
              lifecycleGeneration !== expectedGeneration
            ) {
              return;
            }
            stopPolling();
            setState((current) =>
              (current.kind === "queued" || current.kind === "running") &&
              current.jobId === jobId
                ? { ...current, connection: "live" }
                : current,
            );
          },
        });
      } catch {
        startPolling(jobId);
      }
    };
    const resumeJob = async (
      jobId: string,
      plan: PlanSummary,
      fallbackCursor: string | null,
    ) => {
      stopRealtime();
      planSnapshot = plan;
      activeJobId = jobId;
      terminalLatched = false;
      lifecycleGeneration += 1;
      const expectedGeneration = lifecycleGeneration;
      latestEventId = restoreLastEventId(jobId) ?? fallbackCursor;
      const job = await api.getJob(jobId);
      const result = await applyJob(job, [], expectedGeneration);
      if (result === "active") {
        openRealtime(jobId, job.latestEventId);
      }
    };
    const applyPlanWithoutJob = async (plan: PlanSummary) => {
      activeJobId = null;
      terminalLatched = true;
      lifecycleGeneration += 1;
      stopRealtime();
      if (plan.status === "ready") {
        if (plan.currentVersionNo === null) {
          setState({ kind: "empty", tripId: plan.tripId });
          return;
        }
        const expectedGeneration = lifecycleGeneration;
        const version = await api.getPlanVersion(plan.id, plan.currentVersionNo);
        if (!stopped && lifecycleGeneration === expectedGeneration) {
          setState({ kind: "ready", plan, version });
        }
      } else if (plan.status === "queued" || plan.status === "generating") {
        setState({
          cancelRequested: false,
          connection: "polling",
          jobId: null,
          kind: plan.status === "queued" ? "queued" : "running",
          progress: 0,
          stage: plan.status,
        });
      } else if (plan.status === "failed") {
        setState({ errorCode: "plan_failed", jobId: null, kind: "failed", tripId: plan.tripId });
      } else if (plan.status === "needs_input") {
        setState({ jobId: null, kind: "needs_input", questions: [], tripId: plan.tripId });
      } else {
        setState({ kind: "empty", tripId: plan.tripId });
      }
    };
    const initialize = async () => {
      try {
        const plan = await api.getPlan(planId);
        if (stopped) {
          return;
        }
        planSnapshot = plan;
        const jobId = plan.currentJobId ?? initialJobId;
        if (jobId !== null) {
          await resumeJob(jobId, plan, null);
          return;
        }
        await applyPlanWithoutJob(plan);
      } catch (error) {
        failSafely(error);
      }
    };
    const refreshAfterReconnect = () => {
      void api
        .getPlan(planId)
        .then(async (plan) => {
          if (stopped) {
            return;
          }
          planSnapshot = plan;
          if (plan.currentJobId === null) {
            await applyPlanWithoutJob(plan);
          } else if (plan.currentJobId === activeJobId) {
            await pollJob(plan.currentJobId);
          } else {
            await resumeJob(plan.currentJobId, plan, null);
          }
        })
        .catch(failSafely);
    };

    window.addEventListener("online", refreshAfterReconnect);
    void initialize();
    return () => {
      stopped = true;
      window.removeEventListener("online", refreshAfterReconnect);
      stopRealtime();
    };
  }, [api, initialJobId, planId, pollIntervalMs, reloadKey, subscribe]);

  async function cancelJob() {
    if ((state.kind !== "queued" && state.kind !== "running") || state.jobId === null) {
      return;
    }
    setCancelling(true);
    try {
      const job = await api.cancelJob(state.jobId);
      if (job.id !== state.jobId || job.planId !== planId) {
        throw new PlanningApiError(502, "invalid_api_response");
      }
      if (job.status === "cancelled") {
        setState({ errorCode: null, jobId: job.id, kind: "cancelled", tripId: null });
      } else {
        setState((current) =>
          current.kind === "queued" || current.kind === "running"
            ? { ...current, cancelRequested: true }
            : current,
        );
      }
    } catch (error) {
      setState({
        kind: "error",
        status: error instanceof PlanningApiError ? error.status : 503,
        traceId: error instanceof PlanningApiError ? error.traceId : null,
      });
    } finally {
      setCancelling(false);
    }
  }

  if (state.kind === "loading") {
    return <LoadingState />;
  }
  if (state.kind === "queued" || state.kind === "running") {
    return (
      <ProgressState
        cancelling={cancelling}
        onCancel={cancelJob}
        state={state}
      />
    );
  }
  if (state.kind === "ready") {
    return (
      <main className="min-h-screen bg-slate-950 px-4 py-8 text-slate-100 sm:px-6 sm:py-12">
        <div className="mx-auto w-full max-w-7xl">
          <header className="mb-8">
            <p className="text-sm font-semibold tracking-[0.18em] text-cyan-300 uppercase">
              规划完成 · 版本 {state.version.versionNo}
            </p>
            <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">你的旅行计划</h1>
            <p className="mt-3 text-sm text-slate-400">计划编号：{state.plan.id}</p>
          </header>
          <PlanResults mapLoader={mapLoader} version={state.version} />
        </div>
      </main>
    );
  }
  if (state.kind === "needs_input") {
    return <NeedsInputState state={state} />;
  }
  if (state.kind === "failed" || state.kind === "cancelled") {
    return (
      <TerminalState
        errorCode={state.errorCode}
        kind={state.kind}
        onRetry={() => setReloadKey((value) => value + 1)}
        tripId={state.tripId}
      />
    );
  }
  if (state.kind === "empty") {
    return <EmptyState tripId={state.tripId} />;
  }
  if (state.kind !== "error") {
    return null;
  }
  return (
    <ErrorState
      onRetry={() => setReloadKey((value) => value + 1)}
      status={state.status}
      traceId={state.traceId}
    />
  );
}

function LoadingState() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 px-4 text-slate-100">
      <section aria-busy="true" aria-live="polite" className="text-center" role="status">
        <div className="mx-auto h-10 w-10 animate-pulse rounded-full bg-cyan-300/60" />
        <h1 className="mt-5 text-xl font-semibold">正在恢复规划状态…</h1>
        <p className="mt-2 text-sm text-slate-400">刷新页面不会重新创建任务。</p>
      </section>
    </main>
  );
}

function ProgressState({
  cancelling,
  onCancel,
  state,
}: Readonly<{
  cancelling: boolean;
  onCancel: () => void;
  state: Extract<ViewState, { kind: "queued" | "running" }>;
}>) {
  const percentage = Math.round(state.progress);
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 px-4 py-10 text-slate-100">
      <section aria-busy="true" className="w-full max-w-2xl rounded-3xl border border-white/10 bg-white/5 p-6 sm:p-9">
        <p className="text-sm font-semibold tracking-[0.18em] text-cyan-300 uppercase">
          {state.kind === "queued" ? "等待规划" : "Agent 正在规划"}
        </p>
        <h1 className="mt-3 text-3xl font-semibold">
          {state.kind === "queued" ? "任务已进入队列" : stageLabel(state.stage)}
        </h1>
        <p aria-live="polite" className="mt-3 text-sm text-slate-300" role="status">
          {connectionLabel(state.connection)} · {percentage}%
        </p>
        <div aria-label={`规划进度 ${percentage}%`} aria-valuemax={100} aria-valuemin={0} aria-valuenow={percentage} className="mt-6 h-3 overflow-hidden rounded-full bg-slate-800" role="progressbar">
          <div className="h-full rounded-full bg-cyan-300 transition-[width]" style={{ width: `${percentage}%` }} />
        </div>
        <p className="mt-5 text-sm leading-6 text-slate-400">
          地点、天气与地理信息会并行核实；天气不可用时计划仍可能以明确警告降级完成。
        </p>
        {state.jobId !== null ? (
          <button
            className="mt-7 min-h-11 rounded-full border border-white/15 px-5 py-2 text-sm font-semibold text-slate-200 hover:bg-white/10 focus:outline-none focus:ring-2 focus:ring-cyan-200 disabled:cursor-wait disabled:opacity-60"
            disabled={cancelling || state.cancelRequested}
            onClick={onCancel}
            type="button"
          >
            {cancelling || state.cancelRequested ? "正在取消…" : "取消规划"}
          </button>
        ) : null}
      </section>
    </main>
  );
}

function NeedsInputState({ state }: Readonly<{ state: Extract<ViewState, { kind: "needs_input" }> }>) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 px-4 py-10 text-slate-100">
      <section className="w-full max-w-2xl rounded-3xl border border-amber-300/25 bg-amber-950/20 p-6 sm:p-9" role="status">
        <p className="text-sm font-semibold tracking-[0.18em] text-amber-300 uppercase">需要补充信息</p>
        <h1 className="mt-3 text-3xl font-semibold text-amber-50">规划在歧义处安全暂停</h1>
        <p className="mt-3 leading-7 text-amber-50/80">系统没有擅自选择目的地或放宽硬约束。请核对以下问题后修改旅行需求。</p>
        {state.questions.length > 0 ? (
          <ul className="mt-5 list-disc space-y-2 pl-5 text-sm leading-6 text-amber-50">
            {state.questions.map((question) => <li key={question}>{question}</li>)}
          </ul>
        ) : null}
        <Link className="mt-7 inline-flex min-h-11 items-center rounded-full bg-amber-200 px-5 py-2 font-semibold text-slate-950 focus:outline-none focus:ring-2 focus:ring-amber-100" href="/trips/new">
          修改旅行需求
        </Link>
      </section>
    </main>
  );
}

function TerminalState({
  errorCode,
  kind,
  onRetry,
  tripId,
}: Readonly<{
  errorCode: string | null;
  kind: "failed" | "cancelled";
  onRetry: () => void;
  tripId: string | null;
}>) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 px-4 py-10 text-slate-100">
      <section className="w-full max-w-xl rounded-3xl border border-white/10 bg-white/5 p-6 sm:p-9" role="status">
        <h1 className="text-3xl font-semibold">{kind === "cancelled" ? "规划已取消" : "本次规划未能完成"}</h1>
        <p className="mt-3 leading-7 text-slate-300">
          {kind === "cancelled" ? "没有发布半成品版本。" : "已有计划版本不会被本次失败覆盖，请稍后重试。"}
        </p>
        {errorCode !== null && /^[a-z0-9_]{1,64}$/.test(errorCode) ? (
          <p className="mt-3 font-mono text-xs text-slate-400">错误代码：{errorCode}</p>
        ) : null}
        <div className="mt-7 flex flex-col gap-3 sm:flex-row">
          <button className="min-h-11 rounded-full bg-cyan-300 px-5 py-2 font-semibold text-slate-950 focus:outline-none focus:ring-2 focus:ring-cyan-200" onClick={onRetry} type="button">重新检查状态</button>
          {tripId ? <Link className="inline-flex min-h-11 items-center justify-center rounded-full border border-white/15 px-5 py-2 font-semibold text-slate-200 focus:outline-none focus:ring-2 focus:ring-cyan-200" href="/trips/new">修改需求</Link> : null}
        </div>
      </section>
    </main>
  );
}

function EmptyState({ tripId }: Readonly<{ tripId: string | null }>) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 px-4 py-10 text-slate-100">
      <section className="w-full max-w-xl rounded-3xl border border-white/10 bg-white/5 p-6 text-center sm:p-9" role="status">
        <h1 className="text-3xl font-semibold">还没有可展示的行程版本</h1>
        <p className="mt-3 leading-7 text-slate-300">计划资源已存在，但尚未发布通过验证的日程。</p>
        <Link className="mt-7 inline-flex min-h-11 items-center rounded-full bg-cyan-300 px-5 py-2 font-semibold text-slate-950 focus:outline-none focus:ring-2 focus:ring-cyan-200" href={tripId ? "/trips/new" : "/"}>
          {tripId ? "查看或修改需求" : "返回首页"}
        </Link>
      </section>
    </main>
  );
}

function ErrorState({
  onRetry,
  status,
  traceId,
}: Readonly<{ onRetry: () => void; status: number; traceId: string | null }>) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 px-4 py-10 text-slate-100">
      <section className="w-full max-w-xl rounded-3xl border border-rose-300/20 bg-rose-950/20 p-6 sm:p-9" role="alert">
        <h1 className="text-3xl font-semibold text-rose-100">暂时无法读取旅行计划</h1>
        <p className="mt-3 leading-7 text-rose-50/80">请检查网络后重试。服务端详细信息不会显示在此页面。</p>
        {status === 401 ? <a className="mt-5 block text-sm font-semibold text-rose-100 underline" href="/api/auth/login">重新登录</a> : null}
        {traceId !== null && /^[0-9a-f]{32}$/.test(traceId) ? <p className="mt-3 break-all font-mono text-xs text-rose-200">追踪编号：{traceId}</p> : null}
        <button className="mt-7 min-h-11 rounded-full bg-rose-200 px-5 py-2 font-semibold text-slate-950 focus:outline-none focus:ring-2 focus:ring-rose-100" onClick={onRetry} type="button">重试</button>
      </section>
    </main>
  );
}

function stageLabel(stage: string): string {
  return {
    budget: "正在重算预算",
    complete: "规划已完成，正在同步结果",
    composing: "正在编排每日行程",
    compose: "正在编排每日行程",
    critique: "正在检查计划质量",
    criticizing: "正在检查计划质量",
    optimize: "正在优化路线",
    publish: "正在发布有效版本",
    publishing: "正在发布有效版本",
    requirements: "正在理解旅行需求",
    research: "正在核实地点与天气",
    queued: "任务已进入队列",
    routing: "正在优化路线",
    budgeting: "正在重算预算",
  }[stage] ?? "正在生成旅行计划";
}

function connectionLabel(connection: ConnectionState): string {
  return {
    connecting: "正在连接实时进度",
    live: "实时进度已连接",
    polling: "实时连接中断，已切换状态轮询",
  }[connection];
}

function cursorKey(jobId: string): string {
  return `ai-travel-planner.job.${jobId}.last-event-id`;
}

function storeProgressEvent(jobId: string, event: PlanningEvent): void {
  try {
    sessionStorage.setItem(cursorKey(jobId), event.id);
  } catch {
    // Progress recovery still falls back to the authoritative status endpoint.
  }
}

function restoreLastEventId(jobId: string): string | null {
  try {
    const value = sessionStorage.getItem(cursorKey(jobId));
    return value !== null && /^\d{1,19}$/.test(value) ? value : null;
  } catch {
    return null;
  }
}

function questionsFromEvent(event: PlanningEvent): readonly string[] {
  return questionsFromPayload(event.payload);
}

function questionsFromPayload(payload: Readonly<Record<string, unknown>>): readonly string[] {
  const values = payload.question_codes;
  if (!Array.isArray(values)) {
    return [];
  }
  return [...new Set(values.flatMap((value) => {
    if (typeof value !== "string" || !/^[a-z][a-z0-9_]{1,63}$/.test(value)) {
      return [];
    }
    return [QUESTION_MESSAGES[value] ?? UNKNOWN_QUESTION_MESSAGE];
  }))].slice(0, 10);
}

function isNewerEventId(candidate: string, current: string | null): boolean {
  if (!/^\d{1,19}$/.test(candidate)) {
    return false;
  }
  if (current === null || !/^\d{1,19}$/.test(current)) {
    return true;
  }
  const normalizedCandidate = candidate.replace(/^0+(?=\d)/, "");
  const normalizedCurrent = current.replace(/^0+(?=\d)/, "");
  return normalizedCandidate.length !== normalizedCurrent.length
    ? normalizedCandidate.length > normalizedCurrent.length
    : normalizedCandidate > normalizedCurrent;
}
