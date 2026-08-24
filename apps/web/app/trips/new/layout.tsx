import type { ReactNode } from "react";

import { TripDraftProvider } from "@/features/trips/requirements/trip-draft-provider";

type NewTripLayoutProps = Readonly<{
  children: ReactNode;
}>;

export default function NewTripLayout({ children }: NewTripLayoutProps) {
  return <TripDraftProvider>{children}</TripDraftProvider>;
}
