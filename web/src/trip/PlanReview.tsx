import { ClipboardCheck } from "lucide-react";

export function PlanReview({ notes }: { notes?: string[] }) {
  const items = Array.from(new Set(notes?.map((note) => note.trim()).filter(Boolean)));
  if (!items.length) return null;
  return (
    <details className="mb-3 rounded-xl border border-amber-200 bg-amber-50/80 px-4 py-3 text-sm text-amber-950 dark:border-amber-700/60 dark:bg-amber-950/30 dark:text-amber-100">
      <summary className="cursor-pointer font-medium">
        <ClipboardCheck size={16} className="mx-1 inline-block" aria-hidden />
        出发前核对 · {items.length} 项
      </summary>
      <ul className="mt-2 list-disc space-y-1 pl-5 text-xs leading-5">
        {items.map((item) => <li key={item}>{item}</li>)}
      </ul>
    </details>
  );
}
