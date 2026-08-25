import type { Metadata } from "next";

import { PlanExperience } from "@/features/plans/plan-experience";

export const metadata: Metadata = {
  title: "旅行计划 | AI Travel Planner",
};

type PlanPageProps = Readonly<{
  params: Promise<{ planId: string }>;
  searchParams: Promise<{ job?: string | string[] }>;
}>;

export default async function PlanPage({ params, searchParams }: PlanPageProps) {
  const [{ planId }, query] = await Promise.all([params, searchParams]);
  return (
    <PlanExperience
      initialJobId={typeof query.job === "string" ? query.job : null}
      planId={planId}
    />
  );
}
