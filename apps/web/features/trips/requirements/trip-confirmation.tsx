"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type ReactNode, useRef, useState } from "react";

import { clearTripDraft, type TripDraft } from "./draft";
import {
  type TripFormStep,
  useTripDraft,
} from "./trip-draft-provider";
import {
  submitTripWithGeneratedClient,
  startPlanWithSameOrigin,
  type PlanStarter,
  type TripSubmissionResult,
  type TripSubmitter,
} from "./submit-trip";
import {
  firstStepForErrors,
  formErrorMessages,
  problemDetailsToFormErrors,
  type TripFormErrors,
  validateTripDraft,
} from "./validation";

type TripConfirmationProps = Readonly<{
  startPlanning?: PlanStarter;
  submitTrip?: TripSubmitter;
}>;

export function TripConfirmation({
  startPlanning = startPlanWithSameOrigin,
  submitTrip = submitTripWithGeneratedClient,
}: TripConfirmationProps) {
  const router = useRouter();
  const { draft, hydrated, resetDraft, setStep } = useTripDraft();
  const [submission, setSubmission] = useState<TripSubmissionResult | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submissionErrors, setSubmissionErrors] = useState<TripFormErrors>({});
  const [createdTripId, setCreatedTripId] = useState<string | null>(null);
  const [planningState, setPlanningState] = useState<"idle" | "starting" | "failed">("idle");
  const idempotencyKey = useRef<string | null>(null);

  if (!hydrated) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-slate-950 px-4 text-slate-100">
        <p aria-live="polite" className="text-sm text-slate-300" role="status">
          正在恢复确认信息…
        </p>
      </main>
    );
  }

  const clientErrors = validateTripDraft(draft);
  const allErrors = { ...clientErrors, ...submissionErrors };
  const errorMessages = formErrorMessages(allErrors);
  const firstInvalidStep = firstStepForErrors(allErrors);
  const pendingItems = pendingConfirmationItems(draft);

  async function confirmTrip() {
    if (createdTripId !== null) {
      await beginPlanning(createdTripId);
      return;
    }
    setSubmission(null);
    setSubmissionErrors({});
    if (formErrorMessages(clientErrors).length > 0) {
      setStep(firstStepForErrors(clientErrors));
      router.push("/trips/new");
      return;
    }

    setSubmitting(true);
    try {
      const result = await submitTrip(draft);
      setSubmission(result);
      if (result.kind === "success") {
        setCreatedTripId(result.trip.id);
        clearTripDraft();
        await beginPlanning(result.trip.id);
      } else if (result.kind === "problem") {
        setSubmissionErrors(problemDetailsToFormErrors(result.problem));
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function beginPlanning(tripId: string) {
    setPlanningState("starting");
    idempotencyKey.current ??= createIdempotencyKey();
    try {
      const plan = await startPlanning(tripId, idempotencyKey.current);
      router.push(`/plans/${encodeURIComponent(plan.planId)}?job=${encodeURIComponent(plan.jobId)}`);
    } catch {
      setPlanningState("failed");
    }
  }

  function startOver() {
    setSubmission(null);
    setSubmissionErrors({});
    setCreatedTripId(null);
    setPlanningState("idle");
    idempotencyKey.current = null;
    resetDraft();
    router.replace("/trips/new");
  }

  return (
    <main className="min-h-screen bg-slate-950 px-4 py-8 text-slate-100 sm:px-6 sm:py-12">
      <div className="mx-auto w-full max-w-5xl">
        <header>
          <p className="text-sm font-semibold tracking-[0.18em] text-cyan-300 uppercase">
            旅行需求确认
          </p>
          <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">
            请确认规划边界与待补充信息
          </h1>
          <p className="mt-3 max-w-3xl leading-7 text-slate-300">
            确认后会先保存结构化旅行需求，并立即创建可刷新恢复的异步规划任务；地点、天气和预算核实会在任务中进行。
          </p>
        </header>

        <div
          className="mt-8 grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(16rem,1fr)]"
          data-testid="responsive-confirmation-grid"
        >
          <div className="space-y-6">
            <SummarySection
              editLabel="编辑目的地与日期"
              editStep="basics"
              onEdit={setStep}
              title="目的地与日期"
            >
              <DescriptionList
                items={[
                  ["行程名称", draft.title.trim() || "提交后按目的地生成"],
                  ["目的地", draft.destination || "尚未填写"],
                  ["日期", dateRange(draft)],
                  ["时区", draft.timezone],
                ]}
              />
            </SummarySection>

            <SummarySection
              editLabel="编辑预算与人员"
              editStep="budget"
              onEdit={setStep}
              title="预算与出行人员"
            >
              <DescriptionList
                items={[
                  [
                    "总预算",
                    budgetSummary(draft),
                  ],
                  ["总人数", `${draft.party.reduce((sum, item) => sum + item.count, 0)} 人`],
                ]}
              />
              <p className="mt-4 rounded-xl border border-amber-300/20 bg-amber-950/20 p-3 text-sm leading-6 text-amber-100">
                预算口径：包含行程期间住宿、当地交通、餐饮和活动，不含往返目的地的大交通；实际价格仍需在规划结果中逐项核实。
              </p>
              <ul className="mt-4 space-y-2 text-sm text-slate-300">
                {draft.party.map((participant, index) => (
                  <li className="rounded-xl bg-slate-950/50 px-3 py-2" key={index}>
                    {ageGroupLabel(participant.age_group)} × {participant.count}
                    {participant.mobility_profile.trim()
                      ? `；行动需求：${participant.mobility_profile.trim()}`
                      : ""}
                  </li>
                ))}
              </ul>
            </SummarySection>

            <SummarySection
              editLabel="编辑偏好与特殊要求"
              editStep="preferences"
              onEdit={setStep}
              title="偏好与特殊要求"
            >
              <DescriptionList
                items={[
                  ["旅行节奏", paceLabel(draft.pace)],
                  ["特殊要求", draft.special_requirements.trim() || "未填写"],
                ]}
              />
              {draft.preferences.length > 0 ? (
                <ul className="mt-4 space-y-2">
                  {draft.preferences.map((preference, index) => (
                    <li className="rounded-xl bg-slate-950/50 px-3 py-2 text-sm" key={index}>
                      <span className="font-medium text-cyan-200">{preference.category}</span>
                      <span className="text-slate-300">：{preference.value}</span>
                      <span className="ml-2 text-xs text-slate-400">
                        权重 {Math.round(preference.weight * 100)}%
                        {preference.hard_constraint ? " · 硬约束" : " · 软偏好"}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-4 text-sm text-slate-400">未添加结构化偏好。</p>
              )}
            </SummarySection>
          </div>

          <aside className="space-y-5 lg:sticky lg:top-6 lg:self-start">
            <section
              aria-labelledby="pending-title"
              className="rounded-3xl border border-amber-300/20 bg-amber-950/20 p-5"
            >
              <h2 className="text-lg font-semibold text-amber-100" id="pending-title">
                待确认信息
              </h2>
              {pendingItems.length > 0 ? (
                <ul className="mt-3 list-disc space-y-2 pl-5 text-sm leading-6 text-amber-50/90">
                  {pendingItems.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              ) : (
                <p className="mt-3 text-sm leading-6 text-amber-50/90">
                  当前没有阻断提交的信息；地点与价格仍会在后续规划阶段核实。
                </p>
              )}
            </section>

            <SubmissionStatus
              errors={errorMessages}
              planningState={planningState}
              submission={submission}
            />

            <div className="rounded-3xl border border-white/10 bg-white/5 p-5">
              {errorMessages.length > 0 ? (
                <EditLink label="返回修正错误" onEdit={setStep} step={firstInvalidStep} />
              ) : null}
              <button
                className="mt-3 min-h-11 w-full rounded-full bg-cyan-300 px-5 py-2.5 font-semibold text-slate-950 transition hover:bg-cyan-200 focus:outline-none focus:ring-2 focus:ring-cyan-200 disabled:cursor-wait disabled:opacity-60"
                disabled={submitting || planningState === "starting"}
                onClick={confirmTrip}
                type="button"
              >
                {submitting
                  ? "正在提交…"
                  : planningState === "starting"
                    ? "正在启动规划…"
                    : createdTripId !== null
                      ? "重新启动规划"
                    : "确认需求并开始规划"}
              </button>
              <button
                className="mt-3 min-h-11 w-full rounded-full border border-white/15 px-5 py-2.5 text-sm font-semibold text-slate-200 hover:bg-white/10 focus:outline-none focus:ring-2 focus:ring-cyan-200"
                onClick={startOver}
                type="button"
              >
                清空并重新填写
              </button>
            </div>
          </aside>
        </div>
      </div>
    </main>
  );
}

type SummarySectionProps = Readonly<{
  children: ReactNode;
  editLabel: string;
  editStep: TripFormStep;
  onEdit: (step: TripFormStep) => void;
  title: string;
}>;

function SummarySection({
  children,
  editLabel,
  editStep,
  onEdit,
  title,
}: SummarySectionProps) {
  return (
    <section className="rounded-3xl border border-white/10 bg-white/5 p-5 sm:p-7">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <h2 className="text-xl font-semibold">{title}</h2>
        <EditLink label={editLabel} onEdit={onEdit} step={editStep} />
      </div>
      <div className="mt-5">{children}</div>
    </section>
  );
}

function EditLink({
  label,
  onEdit,
  step,
}: Readonly<{
  label: string;
  onEdit: (step: TripFormStep) => void;
  step: TripFormStep;
}>) {
  return (
    <Link
      className="inline-flex min-h-11 items-center justify-center rounded-full border border-cyan-300/40 px-4 py-2 text-sm font-semibold text-cyan-200 hover:bg-cyan-300/10 focus:outline-none focus:ring-2 focus:ring-cyan-200"
      href="/trips/new"
      onClick={() => onEdit(step)}
    >
      {label}
    </Link>
  );
}

function DescriptionList({ items }: Readonly<{ items: readonly (readonly [string, string])[] }>) {
  return (
    <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2">
      {items.map(([term, description]) => (
        <div key={term}>
          <dt className="text-xs font-semibold tracking-wide text-slate-400 uppercase">{term}</dt>
          <dd className="mt-1 break-words text-sm leading-6 text-slate-100">{description}</dd>
        </div>
      ))}
    </dl>
  );
}

function SubmissionStatus({
  errors,
  planningState,
  submission,
}: Readonly<{
  errors: readonly string[];
  planningState: "idle" | "starting" | "failed";
  submission: TripSubmissionResult | null;
}>) {
  if (submission?.kind === "success") {
    return (
      <section
        aria-live="polite"
        className="rounded-3xl border border-emerald-300/30 bg-emerald-950/30 p-5"
        role="status"
      >
        <h2 className="font-semibold text-emerald-200">
          {planningState === "failed" ? "旅行需求已保存，但规划尚未启动" : "旅行需求已保存"}
        </h2>
        <p className="mt-2 break-all text-sm text-emerald-50/90">
          需求编号：{submission.trip.id}；状态：{submission.trip.status}
        </p>
        {planningState === "failed" ? (
          <p className="mt-2 text-sm leading-6 text-amber-100">
            没有重复创建需求。请使用下方按钮重试启动规划。
          </p>
        ) : null}
      </section>
    );
  }

  if (submission?.kind === "problem" && submission.problem.status === 401) {
    return (
      <section
        aria-live="assertive"
        className="rounded-3xl border border-amber-300/30 bg-amber-950/30 p-5"
        role="alert"
      >
        <h2 className="font-semibold text-amber-100">登录状态已失效</h2>
        <p className="mt-2 text-sm leading-6 text-amber-50/90">
          草稿仍保存在当前标签页中。重新登录后可继续确认并保存。
        </p>
        <a
          className="mt-4 inline-flex min-h-11 items-center rounded-full bg-amber-200 px-4 py-2 text-sm font-semibold text-slate-950 focus:outline-none focus:ring-2 focus:ring-amber-100"
          href="/api/auth/login"
        >
          重新登录
        </a>
      </section>
    );
  }

  if (errors.length > 0) {
    return (
      <section
        aria-live="assertive"
        className="rounded-3xl border border-rose-300/30 bg-rose-950/30 p-5"
        role="alert"
      >
        <h2 className="font-semibold text-rose-200">请修正后再提交</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-rose-100">
          {errors.map((error) => (
            <li key={error}>{error}</li>
          ))}
        </ul>
        {submission?.kind === "problem" && safeTraceId(submission.problem.trace_id) ? (
          <p className="mt-3 break-all font-mono text-xs text-rose-200">
            追踪编号：{submission.problem.trace_id}
          </p>
        ) : null}
      </section>
    );
  }

  if (submission?.kind === "problem" || submission?.kind === "network_error") {
    return (
      <section
        aria-live="assertive"
        className="rounded-3xl border border-rose-300/30 bg-rose-950/30 p-5"
        role="alert"
      >
        <h2 className="font-semibold text-rose-200">暂时无法保存旅行需求</h2>
        <p className="mt-2 text-sm leading-6 text-rose-100">
          请检查网络后重试；如果问题持续发生，请提供追踪编号给支持人员。
        </p>
        {submission.kind === "problem" && safeTraceId(submission.problem.trace_id) ? (
          <p className="mt-3 break-all font-mono text-xs text-rose-200">
            追踪编号：{submission.problem.trace_id}
          </p>
        ) : null}
      </section>
    );
  }

  return null;
}

function pendingConfirmationItems(draft: TripDraft): string[] {
  const items: string[] = [];
  if (draft.destination_place_id === null) {
    items.push("目的地尚未匹配标准地点；后续地理编码可能需要你消歧。 ");
  }
  if (!draft.title.trim()) {
    items.push("未填写行程名称；保存后将按目的地生成默认名称。 ");
  }
  if (draft.preferences.length === 0) {
    items.push("尚未添加兴趣或饮食偏好；计划将采用通用候选。 ");
  }
  return items.map((item) => item.trim());
}

function dateRange(draft: TripDraft): string {
  if (!draft.start_date || !draft.end_date) {
    return "尚未填写完整日期";
  }
  return `${draft.start_date} 至 ${draft.end_date}`;
}

function budgetSummary(draft: TripDraft): string {
  if (draft.budget.amount_minor < 0) {
    return "尚未填写";
  }
  return `${draft.budget.currency} ${draft.budget.amount_minor.toLocaleString("zh-CN")}（最小货币单位）`;
}

function ageGroupLabel(ageGroup: TripDraft["party"][number]["age_group"]): string {
  return {
    infant: "婴幼儿",
    child: "儿童",
    adult: "成人",
    senior: "长者",
  }[ageGroup];
}

function paceLabel(pace: TripDraft["pace"]): string {
  return { slow: "舒缓", moderate: "适中", active: "充实" }[pace];
}

function safeTraceId(traceId: string): boolean {
  return /^[0-9a-f]{32}$/.test(traceId);
}

function createIdempotencyKey(): string {
  if (typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (value) => value.toString(16).padStart(2, "0")).join("");
}
