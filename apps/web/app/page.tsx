import Link from "next/link";

export default function HomePage() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 px-6 py-16 text-slate-100">
      <section
        aria-labelledby="application-title"
        className="w-full max-w-3xl rounded-3xl border border-white/10 bg-white/5 p-8 shadow-2xl shadow-cyan-950/30 backdrop-blur sm:p-12"
      >
        <p className="mb-4 text-sm font-semibold uppercase tracking-[0.24em] text-cyan-300">
          日本自由行需求助手
        </p>
        <h1
          id="application-title"
          className="text-4xl font-semibold tracking-tight sm:text-6xl"
        >
          AI Travel Planner
        </h1>
        <p className="mt-6 max-w-2xl text-base leading-7 text-slate-300 sm:text-lg">
          用结构化步骤记录目的地、日期、预算、同行人员与旅行偏好，再确认规划边界。
        </p>
        <div className="mt-8 flex flex-col gap-3 sm:flex-row">
          <a
            className="inline-flex min-h-11 items-center justify-center rounded-full bg-cyan-300 px-6 py-2.5 font-semibold text-slate-950 transition hover:bg-cyan-200 focus:outline-none focus:ring-2 focus:ring-cyan-200 focus:ring-offset-2 focus:ring-offset-slate-950"
            href="/api/auth/login"
          >
            登录并创建旅行需求
          </a>
          <Link
            className="inline-flex min-h-11 items-center justify-center rounded-full border border-white/20 px-6 py-2.5 font-semibold text-slate-100 transition hover:bg-white/10 focus:outline-none focus:ring-2 focus:ring-cyan-200 focus:ring-offset-2 focus:ring-offset-slate-950"
            href="/trips/new"
          >
            先填写本地草稿
          </Link>
        </div>
      </section>
    </main>
  );
}
