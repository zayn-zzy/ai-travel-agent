import type { Metadata } from "next";

import { TripConfirmation } from "@/features/trips/requirements/trip-confirmation";

export const metadata: Metadata = {
  title: "确认旅行需求 | AI Travel Planner",
};

export default function ConfirmTripPage() {
  return <TripConfirmation />;
}
