export default function HomePage() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 px-6 py-16 text-slate-100">
      <section
        aria-labelledby="application-title"
        className="w-full max-w-3xl rounded-3xl border border-white/10 bg-white/5 p-8 shadow-2xl shadow-cyan-950/30 backdrop-blur sm:p-12"
      >
        <p className="mb-4 text-sm font-semibold uppercase tracking-[0.24em] text-cyan-300">
          工程骨架已就绪
        </p>
        <h1
          id="application-title"
          className="text-4xl font-semibold tracking-tight sm:text-6xl"
        >
          AI Travel Planner
        </h1>
        <p className="mt-6 max-w-2xl text-base leading-7 text-slate-300 sm:text-lg">
          Next.js、TypeScript、Tailwind CSS 与前端测试基线已经完成配置。
        </p>
      </section>
    </main>
  );
}
