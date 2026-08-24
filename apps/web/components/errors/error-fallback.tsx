"use client";

type ErrorFallbackProps = Readonly<{
  digest: string | undefined;
  reset: () => void;
}>;

const SAFE_DIGEST_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/;

export function ErrorFallback({ digest, reset }: ErrorFallbackProps) {
  const safeDigest = digest && SAFE_DIGEST_PATTERN.test(digest) ? digest : undefined;

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 px-6 py-16 text-slate-100">
      <section
        aria-labelledby="error-title"
        aria-live="polite"
        className="w-full max-w-xl rounded-3xl border border-rose-300/20 bg-white/5 p-8 shadow-2xl shadow-rose-950/20 sm:p-10"
      >
        <p className="text-sm font-semibold uppercase tracking-[0.2em] text-rose-300">
          页面暂时不可用
        </p>
        <h1 id="error-title" className="mt-4 text-3xl font-semibold tracking-tight">
          我们没有完成这次请求
        </h1>
        <p className="mt-4 leading-7 text-slate-300">
          请重试。如果问题持续发生，请将错误参考提供给支持人员。
        </p>
        {safeDigest ? (
          <p className="mt-3 font-mono text-xs text-slate-400">错误参考：{safeDigest}</p>
        ) : null}
        <button
          className="mt-8 rounded-full bg-cyan-300 px-5 py-2.5 font-semibold text-slate-950 transition hover:bg-cyan-200 focus:outline-none focus:ring-2 focus:ring-cyan-200 focus:ring-offset-2 focus:ring-offset-slate-950"
          onClick={reset}
          type="button"
        >
          重试
        </button>
      </section>
    </main>
  );
}
