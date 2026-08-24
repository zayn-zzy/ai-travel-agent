"use client";

import { ErrorFallback } from "@/components/errors/error-fallback";

type GlobalErrorBoundaryProps = Readonly<{
  error: Error & { digest?: string };
  reset: () => void;
}>;

export default function GlobalErrorBoundary({ error, reset }: GlobalErrorBoundaryProps) {
  return (
    <html lang="zh-CN">
      <body>
        <ErrorFallback digest={error.digest} reset={reset} />
      </body>
    </html>
  );
}
