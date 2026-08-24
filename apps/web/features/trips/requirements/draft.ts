import type { TripCreate } from "@ai-travel/api-client";

const DRAFT_STORAGE_KEY = "ai-travel-planner.trip-draft.v1";
const DRAFT_STORAGE_VERSION = 1;

type Present<Value> = Exclude<Value, null | undefined>;
type RequiredPresent<Value> = {
  [Field in keyof Value]-?: Present<Value[Field]>;
};

type ApiPartyItem = Present<TripCreate["party"]>[number];
type ApiPreferenceItem = Present<TripCreate["preferences"]>[number];

export type PartyDraft = RequiredPresent<ApiPartyItem>;
export type PreferenceDraft = RequiredPresent<ApiPreferenceItem>;

/** UI editing state whose field types all originate from the generated API request. */
export type TripDraft = RequiredPresent<
  Omit<
    TripCreate,
    | "destination_place_id"
    | "party"
    | "preferences"
    | "special_requirements"
    | "title"
  >
> & {
  destination_place_id: Exclude<TripCreate["destination_place_id"], undefined>;
  party: PartyDraft[];
  preferences: PreferenceDraft[];
  special_requirements: Present<TripCreate["special_requirements"]>;
  title: Present<TripCreate["title"]>;
};

type StoredTripDraft = Readonly<{
  draft: TripDraft;
  version: typeof DRAFT_STORAGE_VERSION;
}>;

export function createEmptyTripDraft(): TripDraft {
  return {
    title: "",
    destination: "",
    destination_place_id: null,
    start_date: "",
    end_date: "",
    budget: {
      // -1 is an editing sentinel for an untouched required input. It can
      // never pass validation or reach the generated API client.
      amount_minor: -1,
      currency: "JPY",
    },
    party: [
      {
        age_group: "adult",
        mobility_profile: "",
        count: 2,
      },
    ],
    preferences: [],
    pace: "moderate",
    timezone: "Asia/Tokyo",
    special_requirements: "",
  };
}

export function cloneTripDraft(draft: TripDraft): TripDraft {
  return {
    ...draft,
    budget: { ...draft.budget },
    party: draft.party.map((participant) => ({ ...participant })),
    preferences: draft.preferences.map((preference) => ({ ...preference })),
  };
}

export function toTripCreate(draft: TripDraft): TripCreate {
  const title = draft.title.trim();
  const specialRequirements = draft.special_requirements.trim();

  return {
    ...(title ? { title } : {}),
    destination: draft.destination.trim(),
    destination_place_id: draft.destination_place_id,
    start_date: draft.start_date,
    end_date: draft.end_date,
    budget: { ...draft.budget },
    party: draft.party.map((participant) => ({
      ...participant,
      mobility_profile: participant.mobility_profile.trim() || "standard",
    })),
    preferences: draft.preferences.map((preference) => ({
      ...preference,
      category: preference.category.trim(),
      value: preference.value.trim(),
    })),
    pace: draft.pace,
    timezone: draft.timezone,
    special_requirements: specialRequirements || null,
  };
}

export function saveTripDraft(draft: TripDraft): void {
  try {
    const stored: StoredTripDraft = {
      draft: cloneTripDraft(draft),
      version: DRAFT_STORAGE_VERSION,
    };
    window.sessionStorage.setItem(DRAFT_STORAGE_KEY, JSON.stringify(stored));
  } catch {
    // A blocked or full storage area must not make the form unusable.
  }
}

export function loadTripDraft(): TripDraft | null {
  try {
    const serialized = window.sessionStorage.getItem(DRAFT_STORAGE_KEY);
    if (serialized === null) {
      return null;
    }
    const value: unknown = JSON.parse(serialized);
    if (!isRecord(value) || value.version !== DRAFT_STORAGE_VERSION || !isTripDraft(value.draft)) {
      return null;
    }
    return cloneTripDraft(value.draft);
  } catch {
    return null;
  }
}

export function clearTripDraft(): void {
  try {
    window.sessionStorage.removeItem(DRAFT_STORAGE_KEY);
  } catch {
    // Storage is a progressive enhancement; in-memory state remains available.
  }
}

function isTripDraft(value: unknown): value is TripDraft {
  if (!isRecord(value) || !isRecord(value.budget)) {
    return false;
  }

  return (
    typeof value.title === "string" &&
    typeof value.destination === "string" &&
    (value.destination_place_id === null || typeof value.destination_place_id === "string") &&
    typeof value.start_date === "string" &&
    typeof value.end_date === "string" &&
    isFiniteInteger(value.budget.amount_minor) &&
    typeof value.budget.currency === "string" &&
    Array.isArray(value.party) &&
    value.party.length > 0 &&
    value.party.every(isPartyDraft) &&
    Array.isArray(value.preferences) &&
    value.preferences.every(isPreferenceDraft) &&
    isPace(value.pace) &&
    typeof value.timezone === "string" &&
    typeof value.special_requirements === "string"
  );
}

function isPartyDraft(value: unknown): value is PartyDraft {
  return (
    isRecord(value) &&
    isAgeGroup(value.age_group) &&
    typeof value.mobility_profile === "string" &&
    isFiniteInteger(value.count)
  );
}

function isPreferenceDraft(value: unknown): value is PreferenceDraft {
  return (
    isRecord(value) &&
    typeof value.category === "string" &&
    typeof value.value === "string" &&
    typeof value.weight === "number" &&
    Number.isFinite(value.weight) &&
    typeof value.hard_constraint === "boolean"
  );
}

function isAgeGroup(value: unknown): value is PartyDraft["age_group"] {
  return value === "infant" || value === "child" || value === "adult" || value === "senior";
}

function isPace(value: unknown): value is TripDraft["pace"] {
  return value === "slow" || value === "moderate" || value === "active";
}

function isFiniteInteger(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && Number.isInteger(value);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}
