import { useEffect, useState } from "react";
import { api, type TripShare } from "@/api/client";
import { PlanPanel } from "@/components/PlanPanel";

export function ShareView({ token }: { token: string }) {
  const [share, setShare] = useState<TripShare | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    setShare(null);
    setError("");
    api.getShare(token).then(
      (data) => { if (active) setShare(data); },
      (reason) => { if (active) setError((reason as Error).message || "无法读取分享行程"); },
    );
    return () => { active = false; };
  }, [token]);

  if (error) {
    return (
      <main className="flex h-full items-center justify-center p-6">
        <section className="card w-full max-w-lg p-8 text-center">
          <p className="text-xs uppercase tracking-widest text-sun-600">WayPoint · 只读分享</p>
          <h1 className="mt-3 font-display text-2xl font-semibold">这条分享链接不可用</h1>
          <p className="mt-2 text-sm text-ink-500 dark:text-ink-300">{error}</p>
        </section>
      </main>
    );
  }

  if (!share) {
    return <main className="flex h-full items-center justify-center text-sm text-ink-500" role="status">正在加载分享行程…</main>;
  }

  return (
    <main className="flex h-full flex-col overflow-hidden">
      <header className="flex shrink-0 items-center gap-3 border-b border-ink-100 bg-white px-5 py-3 dark:border-ink-800 dark:bg-ink-900">
        <span className="rounded-lg bg-sun-100 px-2.5 py-1 text-xs font-semibold text-sun-700 dark:bg-sun-500/15 dark:text-sun-300">只读分享</span>
        <h1 className="min-w-0 flex-1 truncate font-medium">{share.title}</h1>
        <span className="hidden text-xs text-ink-400 sm:inline">任何持有链接的人都可以查看此行程</span>
      </header>
      <div className="min-h-0 flex-1">
        <PlanPanel plan={share.plan} readOnly />
      </div>
    </main>
  );
}
