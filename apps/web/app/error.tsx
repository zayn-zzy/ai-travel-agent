"use client";

import { ErrorFallback } from "@/components/errors/error-fallback";

type ErrorBoundaryProps = Readonly<{
  error: Error & { digest?: string };
  reset: () => void;
}>;

export default function ErrorBoundary({ error, reset }: ErrorBoundaryProps) {
  return <ErrorFallback digest={error.digest} reset={reset} />;
}
