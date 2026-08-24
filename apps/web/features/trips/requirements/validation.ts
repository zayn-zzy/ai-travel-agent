import type { ProblemDetails } from "@ai-travel/api-client";

import type { TripDraft } from "./draft";
import type { TripFormStep } from "./trip-draft-provider";

export type TripFormField =
  | "budget"
  | "dates"
  | "destination"
  | "form"
  | "party"
  | "preferences"
  | "special_requirements"
  | "title"
  | "timezone";

export type TripFormErrors = Partial<Record<TripFormField, string>>;

const REQUIRED_MESSAGES: Readonly<Record<TripFormField, string>> = {
  budget: "请填写有效预算。",
  dates: "请选择出发和结束日期。",
  destination: "请填写目的地。",
  form: "请检查旅行需求后重试。",
  party: "请填写至少一类出行人员。",
  preferences: "请补全偏好分类和值。",
  special_requirements: "请检查特殊要求。",
  title: "请检查行程名称。",
  timezone: "请选择目的地时区。",
};

const INVALID_MESSAGES: Readonly<Record<TripFormField, string>> = {
  budget: "预算必须是 0 至 10 万亿之间的整数最小货币单位。",
  dates: "日期必须有效、先后有序，且行程不超过 31 个自然日。",
  destination: "目的地不能超过 500 个字符。",
  form: "提交内容未通过服务端校验，请返回逐步检查后重试。",
  party: "人员分组须唯一，每组 1–20 人、总人数不超过 20 人。",
  preferences: "偏好须唯一且完整，权重必须在 0 到 1 之间。",
  special_requirements: "特殊要求不能超过 2000 个字符。",
  title: "行程名称不能超过 200 个字符。",
  timezone: "目的地时区格式不正确。",
};

const MAX_BUDGET_MINOR = 10_000_000_000_000;
const MAX_PARTICIPANT_GROUPS = 20;
const MAX_PARTY_SIZE = 20;
const MAX_PREFERENCES = 30;
const MAX_TRIP_DAYS = 31;

export function validateTripStep(draft: TripDraft, step: TripFormStep): TripFormErrors {
  const errors: TripFormErrors = {};

  if (step === "basics") {
    if (draft.title.trim().length > 200) {
      errors.title = INVALID_MESSAGES.title;
    }

    const destination = draft.destination.trim();
    if (!destination) {
      errors.destination = REQUIRED_MESSAGES.destination;
    } else if (destination.length > 500) {
      errors.destination = INVALID_MESSAGES.destination;
    }

    if (!draft.start_date || !draft.end_date) {
      errors.dates = REQUIRED_MESSAGES.dates;
    } else if (!isSupportedDateRange(draft.start_date, draft.end_date)) {
      errors.dates = INVALID_MESSAGES.dates;
    }

    if (!draft.timezone.trim()) {
      errors.timezone = REQUIRED_MESSAGES.timezone;
    } else if (draft.timezone.length > 64 || !isValidTimeZone(draft.timezone)) {
      errors.timezone = INVALID_MESSAGES.timezone;
    }
  }

  if (step === "budget") {
    if (
      !Number.isInteger(draft.budget.amount_minor) ||
      draft.budget.amount_minor < 0 ||
      draft.budget.amount_minor > MAX_BUDGET_MINOR ||
      !/^[A-Z]{3}$/.test(draft.budget.currency)
    ) {
      errors.budget = INVALID_MESSAGES.budget;
    }

    const normalizedGroups = draft.party.map((participant) =>
      normalizedParticipantGroup(participant.age_group, participant.mobility_profile),
    );
    if (
      draft.party.length === 0 ||
      draft.party.length > MAX_PARTICIPANT_GROUPS ||
      new Set(normalizedGroups).size !== normalizedGroups.length ||
      draft.party.reduce((total, participant) => total + participant.count, 0) >
        MAX_PARTY_SIZE ||
      draft.party.some(
        (participant) =>
          !Number.isInteger(participant.count) ||
          participant.count <= 0 ||
          participant.count > MAX_PARTY_SIZE ||
          participant.mobility_profile.trim().length > 100,
      )
    ) {
      errors.party = INVALID_MESSAGES.party;
    }
  }

  if (step === "preferences") {
    const normalizedPreferences = draft.preferences.map((preference) =>
      normalizedPreference(preference.category, preference.value),
    );
    if (
      draft.preferences.length > MAX_PREFERENCES ||
      new Set(normalizedPreferences).size !== normalizedPreferences.length ||
      draft.preferences.some(
        (preference) =>
          !preference.category.trim() ||
          preference.category.trim().length > 50 ||
          !preference.value.trim() ||
          preference.value.trim().length > 255 ||
          !Number.isFinite(preference.weight) ||
          preference.weight < 0 ||
          preference.weight > 1 ||
          !hasHundredthPrecision(preference.weight),
      )
    ) {
      errors.preferences = INVALID_MESSAGES.preferences;
    }

    if (draft.special_requirements.trim().length > 2000) {
      errors.special_requirements = INVALID_MESSAGES.special_requirements;
    }
  }

  return errors;
}

export function validateTripDraft(draft: TripDraft): TripFormErrors {
  return {
    ...validateTripStep(draft, "basics"),
    ...validateTripStep(draft, "budget"),
    ...validateTripStep(draft, "preferences"),
  };
}

export function firstStepForErrors(errors: TripFormErrors): TripFormStep {
  if (errors.form || errors.title || errors.destination || errors.dates || errors.timezone) {
    return "basics";
  }
  if (errors.budget || errors.party) {
    return "budget";
  }
  return "preferences";
}

export function problemDetailsToFormErrors(problem: ProblemDetails): TripFormErrors {
  if (problem.code === "trip_date_range_invalid") {
    return { dates: INVALID_MESSAGES.dates };
  }
  if (problem.code === "request_validation_error") {
    // T007 intentionally reduces validator locations to a request source such
    // as ["body"]. Never infer or disclose an arbitrary nested input path.
    return { form: INVALID_MESSAGES.form };
  }
  return {};
}

export function formErrorMessages(errors: TripFormErrors): string[] {
  return Object.values(errors).filter((message): message is string => message !== undefined);
}

function normalizedParticipantGroup(ageGroup: string, mobilityProfile: string): string {
  return `${ageGroup}\u0000${normalizeForUniqueness(mobilityProfile.trim() || "standard")}`;
}

function normalizedPreference(category: string, value: string): string {
  return `${normalizeForUniqueness(category.trim())}\u0000${normalizeForUniqueness(value.trim())}`;
}

function normalizeForUniqueness(value: string): string {
  // JavaScript lacks Unicode casefold. This covers the MVP's Latin/Chinese/
  // Japanese input and the most common difference from lower-casing.
  return value.toLowerCase().replaceAll("ß", "ss");
}

function isSupportedDateRange(startValue: string, endValue: string): boolean {
  const start = parseDateOnly(startValue);
  const end = parseDateOnly(endValue);
  if (start === null || end === null || end < start) {
    return false;
  }
  return (end - start) / 86_400_000 < MAX_TRIP_DAYS;
}

function parseDateOnly(value: string): number | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (match === null) {
    return null;
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const parsed = new Date(0);
  parsed.setUTCHours(0, 0, 0, 0);
  parsed.setUTCFullYear(year, month - 1, day);
  if (
    parsed.getUTCFullYear() !== year ||
    parsed.getUTCMonth() !== month - 1 ||
    parsed.getUTCDate() !== day
  ) {
    return null;
  }
  return parsed.getTime();
}

function isValidTimeZone(value: string): boolean {
  try {
    new Intl.DateTimeFormat("en", { timeZone: value }).format();
    return true;
  } catch {
    return false;
  }
}

function hasHundredthPrecision(value: number): boolean {
  return value === Math.round(value * 100) / 100;
}
