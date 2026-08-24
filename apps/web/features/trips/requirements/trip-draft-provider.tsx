"use client";

import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  useSyncExternalStore,
} from "react";

import {
  clearTripDraft,
  cloneTripDraft,
  createEmptyTripDraft,
  loadTripDraft,
  saveTripDraft,
  type TripDraft,
} from "./draft";

export const TRIP_FORM_STEPS = ["basics", "budget", "preferences"] as const;
export type TripFormStep = (typeof TRIP_FORM_STEPS)[number];

type TripDraftContextValue = Readonly<{
  draft: TripDraft;
  hydrated: boolean;
  replaceDraft: (draft: TripDraft) => void;
  resetDraft: () => void;
  setStep: (step: TripFormStep) => void;
  step: TripFormStep;
  updateDraft: (update: Partial<TripDraft>) => void;
}>;

const TripDraftContext = createContext<TripDraftContextValue | null>(null);
const subscribeToHydration = () => () => undefined;
const getClientHydrationSnapshot = () => true;
const getServerHydrationSnapshot = () => false;

type TripDraftProviderProps = Readonly<{
  children: ReactNode;
}>;

export function TripDraftProvider({ children }: TripDraftProviderProps) {
  const [draft, setDraft] = useState<TripDraft>(
    () => loadTripDraft() ?? createEmptyTripDraft(),
  );
  const [step, setStep] = useState<TripFormStep>("basics");
  const hydrated = useSyncExternalStore(
    subscribeToHydration,
    getClientHydrationSnapshot,
    getServerHydrationSnapshot,
  );

  useEffect(() => {
    if (hydrated) {
      saveTripDraft(draft);
    }
  }, [draft, hydrated]);

  const updateDraft = useCallback((update: Partial<TripDraft>) => {
    setDraft((current) => cloneTripDraft({ ...current, ...update }));
  }, []);

  const replaceDraft = useCallback((replacement: TripDraft) => {
    setDraft(cloneTripDraft(replacement));
  }, []);

  const resetDraft = useCallback(() => {
    clearTripDraft();
    setDraft(createEmptyTripDraft());
    setStep("basics");
  }, []);

  const value = useMemo<TripDraftContextValue>(
    () => ({
      draft,
      hydrated,
      replaceDraft,
      resetDraft,
      setStep,
      step,
      updateDraft,
    }),
    [draft, hydrated, replaceDraft, resetDraft, step, updateDraft],
  );

  return <TripDraftContext.Provider value={value}>{children}</TripDraftContext.Provider>;
}

export function useTripDraft(): TripDraftContextValue {
  const value = useContext(TripDraftContext);
  if (value === null) {
    throw new Error("useTripDraft must be used inside TripDraftProvider");
  }
  return value;
}
