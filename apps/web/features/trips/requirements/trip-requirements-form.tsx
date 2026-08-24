"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";

import type { PartyDraft, PreferenceDraft, TripDraft } from "./draft";
import {
  TRIP_FORM_STEPS,
  type TripFormStep,
  useTripDraft,
} from "./trip-draft-provider";
import {
  formErrorMessages,
  type TripFormErrors,
  validateTripStep,
} from "./validation";

const STEP_CONTENT: Readonly<
  Record<TripFormStep, Readonly<{ eyebrow: string; title: string }>>
> = {
  basics: { eyebrow: "第 1 步，共 3 步", title: "目的地与日期" },
  budget: { eyebrow: "第 2 步，共 3 步", title: "预算与出行人员" },
  preferences: { eyebrow: "第 3 步，共 3 步", title: "节奏、偏好与特殊要求" },
};

const FIELD_FOCUS_TARGET: Readonly<Record<keyof TripFormErrors, string>> = {
  budget: "trip-budget",
  dates: "trip-start-date",
  destination: "trip-destination",
  form: "trip-form-heading",
  party: "party-count-0",
  preferences: "preference-category-0",
  special_requirements: "trip-special-requirements",
  title: "trip-title",
  timezone: "trip-timezone",
};

export function TripRequirementsForm() {
  const router = useRouter();
  const { draft, hydrated, setStep, step, updateDraft } = useTripDraft();
  const [errors, setErrors] = useState<TripFormErrors>({});
  const headingRef = useRef<HTMLHeadingElement>(null);
  const stepIndex = TRIP_FORM_STEPS.indexOf(step);

  useEffect(() => {
    if (hydrated) {
      headingRef.current?.focus();
    }
  }, [hydrated, step]);

  if (!hydrated) {
    return <DraftLoadingState />;
  }

  function submitStep(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextErrors = validateTripStep(draft, step);
    setErrors(nextErrors);
    if (formErrorMessages(nextErrors).length > 0) {
      focusFirstError(nextErrors);
      return;
    }

    if (stepIndex === TRIP_FORM_STEPS.length - 1) {
      router.push("/trips/new/confirm");
      return;
    }
    const nextStep = TRIP_FORM_STEPS[stepIndex + 1];
    if (nextStep !== undefined) {
      setErrors({});
      setStep(nextStep);
    }
  }

  function previousStep() {
    const previous = TRIP_FORM_STEPS[stepIndex - 1];
    if (previous !== undefined) {
      setErrors({});
      setStep(previous);
    }
  }

  return (
    <main className="min-h-screen bg-slate-950 px-4 py-8 text-slate-100 sm:px-6 sm:py-12">
      <div className="mx-auto w-full max-w-4xl">
        <header className="mb-8">
          <p className="text-sm font-semibold tracking-[0.18em] text-cyan-300 uppercase">
            创建旅行需求
          </p>
          <h1
            className="mt-3 text-3xl font-semibold tracking-tight outline-none sm:text-4xl"
            id="trip-form-heading"
            ref={headingRef}
            tabIndex={-1}
          >
            {STEP_CONTENT[step].title}
          </h1>
          <p aria-live="polite" className="mt-2 text-sm text-slate-400">
            {STEP_CONTENT[step].eyebrow}
          </p>
        </header>

        <StepIndicator currentStep={step} />
        <ErrorSummary errors={errors} />

        <form
          aria-label="旅行需求表单"
          className="mt-6 rounded-3xl border border-white/10 bg-white/5 p-5 shadow-xl shadow-cyan-950/20 sm:p-8"
          noValidate
          onSubmit={submitStep}
        >
          {step === "basics" ? (
            <BasicsStep draft={draft} errors={errors} updateDraft={updateDraft} />
          ) : null}
          {step === "budget" ? (
            <BudgetStep draft={draft} errors={errors} updateDraft={updateDraft} />
          ) : null}
          {step === "preferences" ? (
            <PreferencesStep draft={draft} errors={errors} updateDraft={updateDraft} />
          ) : null}

          <div className="mt-8 flex flex-col-reverse gap-3 border-t border-white/10 pt-6 sm:flex-row sm:justify-between">
            {stepIndex > 0 ? (
              <button className={secondaryButtonClass} onClick={previousStep} type="button">
                返回上一步
              </button>
            ) : (
              <span aria-hidden="true" />
            )}
            <button className={primaryButtonClass} type="submit">
              {step === "preferences" ? "查看确认信息" : "继续"}
            </button>
          </div>
        </form>
      </div>
    </main>
  );
}

type StepProps = Readonly<{
  draft: TripDraft;
  errors: TripFormErrors;
  updateDraft: (update: Partial<TripDraft>) => void;
}>;

function BasicsStep({ draft, errors, updateDraft }: StepProps) {
  return (
    <fieldset>
      <legend className="text-xl font-semibold">基本信息</legend>
      <p className="mt-2 text-sm leading-6 text-slate-400">
        日期按目的地当地自然日填写。日本 MVP 默认使用 Asia/Tokyo 时区。
      </p>
      <div
        className="mt-6 grid grid-cols-1 gap-5 sm:grid-cols-2"
        data-testid="responsive-form-grid"
      >
        <FormField
          className="sm:col-span-2"
          controlId="trip-title"
          error={errors.title}
          label="行程名称（可选）"
        >
          <input
            aria-describedby={errors.title ? "trip-title-error" : undefined}
            aria-invalid={errors.title ? true : undefined}
            className={inputClass}
            id="trip-title"
            maxLength={200}
            onChange={(event) => updateDraft({ title: event.target.value })}
            placeholder="例如：京都秋日四天"
            type="text"
            value={draft.title}
          />
        </FormField>
        <FormField
          className="sm:col-span-2"
          controlId="trip-destination"
          error={errors.destination}
          label="目的地"
        >
          <input
            aria-describedby={errors.destination ? "trip-destination-error" : undefined}
            aria-invalid={errors.destination ? true : undefined}
            autoComplete="off"
            className={inputClass}
            id="trip-destination"
            maxLength={500}
            onChange={(event) => updateDraft({ destination: event.target.value })}
            placeholder="京都，日本"
            required
            type="text"
            value={draft.destination}
          />
        </FormField>
        <FormField controlId="trip-start-date" error={errors.dates} label="出发日期">
          <input
            aria-describedby={errors.dates ? "trip-start-date-error" : undefined}
            aria-invalid={errors.dates ? true : undefined}
            className={inputClass}
            id="trip-start-date"
            onChange={(event) => updateDraft({ start_date: event.target.value })}
            required
            type="date"
            value={draft.start_date}
          />
        </FormField>
        <FormField controlId="trip-end-date" error={errors.dates} label="结束日期">
          <input
            aria-describedby={errors.dates ? "trip-end-date-error" : undefined}
            aria-invalid={errors.dates ? true : undefined}
            className={inputClass}
            id="trip-end-date"
            max={maximumEndDate(draft.start_date)}
            min={draft.start_date || undefined}
            onChange={(event) => updateDraft({ end_date: event.target.value })}
            required
            type="date"
            value={draft.end_date}
          />
        </FormField>
        <FormField
          className="sm:col-span-2"
          controlId="trip-timezone"
          error={errors.timezone}
          label="目的地时区"
        >
          <select
            aria-describedby={errors.timezone ? "trip-timezone-error" : undefined}
            aria-invalid={errors.timezone ? true : undefined}
            className={inputClass}
            id="trip-timezone"
            onChange={(event) => updateDraft({ timezone: event.target.value })}
            value={draft.timezone}
          >
            <option value="Asia/Tokyo">Asia/Tokyo（日本）</option>
            <option value="Asia/Shanghai">Asia/Shanghai（中国）</option>
            <option value="UTC">UTC</option>
          </select>
        </FormField>
      </div>
    </fieldset>
  );
}

function BudgetStep({ draft, errors, updateDraft }: StepProps) {
  function updateParty(index: number, update: Partial<PartyDraft>) {
    updateDraft({
      party: draft.party.map((participant, participantIndex) =>
        participantIndex === index ? { ...participant, ...update } : participant,
      ),
    });
  }

  function addPartyGroup() {
    if (draft.party.length >= 20) {
      return;
    }
    updateDraft({
      party: [
        ...draft.party,
        { age_group: "adult", mobility_profile: "", count: 1 },
      ],
    });
  }

  function removePartyGroup(index: number) {
    if (draft.party.length > 1) {
      updateDraft({ party: draft.party.filter((_, participantIndex) => participantIndex !== index) });
    }
  }

  return (
    <fieldset>
      <legend className="text-xl font-semibold">预算与人数</legend>
      <p className="mt-2 text-sm leading-6 text-slate-400">
        预算口径为行程期间住宿、当地交通、餐饮和活动的总上限，不含往返目的地的大交通。
      </p>
      <div
        className="mt-6 grid grid-cols-1 gap-5 sm:grid-cols-2"
        data-testid="responsive-form-grid"
      >
        <FormField controlId="trip-budget" error={errors.budget} label="总预算（最小货币单位）">
          <input
            aria-describedby={
              errors.budget ? "trip-budget-error trip-budget-help" : "trip-budget-help"
            }
            aria-invalid={errors.budget ? true : undefined}
            className={inputClass}
            id="trip-budget"
            inputMode="numeric"
            max={10_000_000_000_000}
            min={0}
            onChange={(event) =>
              updateDraft({
                budget: {
                  ...draft.budget,
                  amount_minor: parseNumberInput(event.target.value),
                },
              })
            }
            required
            step={1}
            type="number"
            value={draft.budget.amount_minor >= 0 ? draft.budget.amount_minor : ""}
          />
          <p className="text-xs leading-5 text-slate-400" id="trip-budget-help">
            JPY 直接填日元；CNY、USD 按分填写。确认页会再次展示这一口径。
          </p>
        </FormField>
        <FormField controlId="trip-currency" error={undefined} label="预算币种">
          <select
            className={inputClass}
            id="trip-currency"
            onChange={(event) =>
              updateDraft({ budget: { ...draft.budget, currency: event.target.value } })
            }
            value={draft.budget.currency}
          >
            <option value="JPY">JPY</option>
            <option value="CNY">CNY</option>
            <option value="USD">USD</option>
          </select>
        </FormField>
      </div>

      <div className="mt-8 space-y-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <h2 className="text-lg font-semibold">出行人员</h2>
          <button
            className={compactButtonClass}
            disabled={draft.party.length >= 20}
            onClick={addPartyGroup}
            type="button"
          >
            添加人员类型
          </button>
        </div>
        {draft.party.map((participant, index) => (
          <div
            className="grid grid-cols-1 gap-4 rounded-2xl border border-white/10 bg-slate-950/40 p-4 sm:grid-cols-3"
            key={`party-${index}`}
          >
            <FormField
              controlId={`party-age-${index}`}
              error={undefined}
              label={`人员类型 ${index + 1}`}
            >
              <select
                className={inputClass}
                id={`party-age-${index}`}
                onChange={(event) =>
                  updateParty(index, { age_group: event.target.value as PartyDraft["age_group"] })
                }
                value={participant.age_group}
              >
                <option value="infant">婴幼儿</option>
                <option value="child">儿童</option>
                <option value="adult">成人</option>
                <option value="senior">长者</option>
              </select>
            </FormField>
            <FormField controlId={`party-count-${index}`} error={errors.party} label="人数">
              <input
                aria-describedby={errors.party ? `party-count-${index}-error` : undefined}
                aria-invalid={errors.party ? true : undefined}
                className={inputClass}
                id={`party-count-${index}`}
                max={20}
                min={1}
                onChange={(event) =>
                  updateParty(index, { count: parseNumberInput(event.target.value) })
                }
                required
                type="number"
                value={participant.count || ""}
              />
            </FormField>
            <FormField
              controlId={`party-mobility-${index}`}
              error={undefined}
              label="行动需求（可选）"
            >
              <input
                className={inputClass}
                id={`party-mobility-${index}`}
                maxLength={100}
                onChange={(event) =>
                  updateParty(index, { mobility_profile: event.target.value })
                }
                placeholder="例如：减少步行"
                type="text"
                value={participant.mobility_profile}
              />
            </FormField>
            {draft.party.length > 1 ? (
              <button
                className="justify-self-start text-sm font-medium text-rose-300 underline-offset-4 hover:underline sm:col-span-3"
                onClick={() => removePartyGroup(index)}
                type="button"
              >
                移除此人员类型
              </button>
            ) : null}
          </div>
        ))}
      </div>
    </fieldset>
  );
}

function PreferencesStep({ draft, errors, updateDraft }: StepProps) {
  function updatePreference(index: number, update: Partial<PreferenceDraft>) {
    updateDraft({
      preferences: draft.preferences.map((preference, preferenceIndex) =>
        preferenceIndex === index ? { ...preference, ...update } : preference,
      ),
    });
  }

  function addPreference() {
    if (draft.preferences.length >= 30) {
      return;
    }
    updateDraft({
      preferences: [
        ...draft.preferences,
        { category: "culture", value: "", weight: 0.5, hard_constraint: false },
      ],
    });
  }

  return (
    <fieldset>
      <legend className="text-xl font-semibold">旅行偏好</legend>
      <div
        className="mt-6 grid grid-cols-1 gap-5 sm:grid-cols-2"
        data-testid="responsive-form-grid"
      >
        <FormField controlId="trip-pace" error={undefined} label="旅行节奏">
          <select
            className={inputClass}
            id="trip-pace"
            onChange={(event) => updateDraft({ pace: event.target.value as TripDraft["pace"] })}
            value={draft.pace}
          >
            <option value="slow">舒缓</option>
            <option value="moderate">适中</option>
            <option value="active">充实</option>
          </select>
        </FormField>
        <div className="flex items-end sm:justify-end">
          <button
            className={compactButtonClass}
            disabled={draft.preferences.length >= 30}
            onClick={addPreference}
            type="button"
          >
            添加偏好
          </button>
        </div>
      </div>

      <div className="mt-5 space-y-4">
        {draft.preferences.length === 0 ? (
          <p className="rounded-2xl border border-dashed border-white/15 p-4 text-sm text-slate-400">
            尚未添加偏好。可以直接继续，也可以添加兴趣、饮食或无障碍要求。
          </p>
        ) : null}
        {draft.preferences.map((preference, index) => (
          <div
            className="grid grid-cols-1 gap-4 rounded-2xl border border-white/10 bg-slate-950/40 p-4 sm:grid-cols-2"
            key={index}
          >
            <FormField
              controlId={`preference-category-${index}`}
              error={errors.preferences}
              label="偏好分类"
            >
              <input
                aria-describedby={
                  errors.preferences ? `preference-category-${index}-error` : undefined
                }
                aria-invalid={errors.preferences ? true : undefined}
                className={inputClass}
                id={`preference-category-${index}`}
                maxLength={50}
                onChange={(event) => updatePreference(index, { category: event.target.value })}
                placeholder="culture / diet / accessibility"
                required
                type="text"
                value={preference.category}
              />
            </FormField>
            <FormField
              controlId={`preference-value-${index}`}
              error={errors.preferences}
              label="偏好内容"
            >
              <input
                aria-describedby={
                  errors.preferences ? `preference-value-${index}-error` : undefined
                }
                aria-invalid={errors.preferences ? true : undefined}
                className={inputClass}
                id={`preference-value-${index}`}
                maxLength={255}
                onChange={(event) => updatePreference(index, { value: event.target.value })}
                placeholder="寺庙、素食、少走路"
                required
                type="text"
                value={preference.value}
              />
            </FormField>
            <FormField
              controlId={`preference-weight-${index}`}
              error={errors.preferences}
              label="权重（0–1）"
            >
              <input
                aria-describedby={
                  errors.preferences ? `preference-weight-${index}-error` : undefined
                }
                aria-invalid={errors.preferences ? true : undefined}
                className={inputClass}
                id={`preference-weight-${index}`}
                max={1}
                min={0}
                onChange={(event) =>
                  updatePreference(index, { weight: Number(event.target.value) })
                }
                step={0.01}
                type="number"
                value={preference.weight}
              />
            </FormField>
            <label className="flex min-h-11 items-center gap-3 self-end rounded-xl border border-white/10 px-3 py-2 text-sm text-slate-200">
              <input
                checked={preference.hard_constraint}
                className="h-5 w-5 accent-cyan-300"
                onChange={(event) =>
                  updatePreference(index, { hard_constraint: event.target.checked })
                }
                type="checkbox"
              />
              必须满足的硬约束
            </label>
            <button
              className="justify-self-start text-sm font-medium text-rose-300 underline-offset-4 hover:underline sm:col-span-2"
              onClick={() =>
                updateDraft({
                  preferences: draft.preferences.filter(
                    (_, preferenceIndex) => preferenceIndex !== index,
                  ),
                })
              }
              type="button"
            >
              移除此偏好
            </button>
          </div>
        ))}
      </div>

      <div className="mt-6">
        <FormField
          controlId="trip-special-requirements"
          error={errors.special_requirements}
          label="其他特殊要求（可选）"
        >
          <textarea
            aria-describedby={
              errors.special_requirements ? "trip-special-requirements-error" : undefined
            }
            aria-invalid={errors.special_requirements ? true : undefined}
            className={`${inputClass} min-h-28 resize-y`}
            id="trip-special-requirements"
            maxLength={2000}
            onChange={(event) => updateDraft({ special_requirements: event.target.value })}
            placeholder="例如：同行者对花生严重过敏；每天安排午休。"
            value={draft.special_requirements}
          />
        </FormField>
      </div>
    </fieldset>
  );
}

type FormFieldProps = Readonly<{
  children: ReactNode;
  className?: string;
  controlId: string;
  error: string | undefined;
  label: string;
}>;

function FormField({ children, className = "", controlId, error, label }: FormFieldProps) {
  const errorId = `${controlId}-error`;
  return (
    <div className={`space-y-2 ${className}`}>
      <label className="block text-sm font-medium text-slate-200" htmlFor={controlId}>
        {label}
      </label>
      {children}
      {error ? (
        <p className="text-sm text-rose-300" id={errorId}>
          {error}
        </p>
      ) : null}
    </div>
  );
}

function StepIndicator({ currentStep }: Readonly<{ currentStep: TripFormStep }>) {
  return (
    <nav aria-label="表单进度">
      <ol className="grid grid-cols-3 gap-2 text-xs sm:text-sm">
        {TRIP_FORM_STEPS.map((item, index) => (
          <li
            aria-current={item === currentStep ? "step" : undefined}
            className={`rounded-full px-2 py-2 text-center font-medium sm:px-4 ${
              item === currentStep
                ? "bg-cyan-300 text-slate-950"
                : "border border-white/10 text-slate-400"
            }`}
            key={item}
          >
            {index + 1}. {STEP_CONTENT[item].title}
          </li>
        ))}
      </ol>
    </nav>
  );
}

function ErrorSummary({ errors }: Readonly<{ errors: TripFormErrors }>) {
  const messages = formErrorMessages(errors);
  return (
    <div aria-live="assertive" className="mt-5" role={messages.length > 0 ? "alert" : undefined}>
      {messages.length > 0 ? (
        <div className="rounded-2xl border border-rose-300/30 bg-rose-950/30 p-4">
          <p className="font-semibold text-rose-200">请检查以下内容：</p>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-rose-100">
            {messages.map((message) => (
              <li key={message}>{message}</li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

function DraftLoadingState() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 px-4 text-slate-100">
      <p aria-live="polite" className="text-sm text-slate-300" role="status">
        正在恢复旅行需求草稿…
      </p>
    </main>
  );
}

function focusFirstError(errors: TripFormErrors) {
  const firstField = Object.keys(errors)[0] as keyof TripFormErrors | undefined;
  if (firstField !== undefined) {
    queueMicrotask(() => document.getElementById(FIELD_FOCUS_TARGET[firstField])?.focus());
  }
}

function parseNumberInput(value: string): number {
  if (!value.trim()) {
    return -1;
  }
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

function maximumEndDate(startDate: string): string | undefined {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(startDate)) {
    return undefined;
  }
  const maximum = new Date(`${startDate}T00:00:00Z`);
  if (Number.isNaN(maximum.getTime())) {
    return undefined;
  }
  maximum.setUTCDate(maximum.getUTCDate() + 30);
  return maximum.toISOString().slice(0, 10);
}

const inputClass =
  "min-h-11 w-full rounded-xl border border-white/15 bg-slate-950/70 px-3 py-2 text-base text-slate-100 outline-none transition placeholder:text-slate-500 focus:border-cyan-300 focus:ring-2 focus:ring-cyan-300/30";
const primaryButtonClass =
  "min-h-11 rounded-full bg-cyan-300 px-6 py-2.5 font-semibold text-slate-950 transition hover:bg-cyan-200 focus:outline-none focus:ring-2 focus:ring-cyan-200 focus:ring-offset-2 focus:ring-offset-slate-950";
const secondaryButtonClass =
  "min-h-11 rounded-full border border-white/20 px-6 py-2.5 font-semibold text-slate-100 transition hover:bg-white/10 focus:outline-none focus:ring-2 focus:ring-cyan-200 focus:ring-offset-2 focus:ring-offset-slate-950";
const compactButtonClass =
  "min-h-11 rounded-full border border-cyan-300/40 px-4 py-2 text-sm font-semibold text-cyan-200 transition hover:bg-cyan-300/10 focus:outline-none focus:ring-2 focus:ring-cyan-200 disabled:cursor-not-allowed disabled:opacity-50";
