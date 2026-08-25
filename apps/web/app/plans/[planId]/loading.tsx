export default function LoadingPlanPage() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 px-4 text-slate-100">
      <p aria-live="polite" className="text-sm text-slate-300" role="status">
        正在加载旅行计划…
      </p>
    </main>
  );
}
