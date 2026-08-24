import type { Metadata } from "next";

import { TripRequirementsForm } from "@/features/trips/requirements/trip-requirements-form";

export const metadata: Metadata = {
  title: "创建旅行需求 | AI Travel Planner",
};

export default function NewTripPage() {
  return <TripRequirementsForm />;
}
