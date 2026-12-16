import { useId, useState } from "react";
import { ChevronDown, Clock3, UsersRound } from "lucide-react";
import type { TravelRequirement } from "@/api/types";
import {
  PARTY_LIMITS,
  detailChanges,
  detailFields,
  timeSummary,
  validBudget,
  type DetailFields,
  type TripContext,
} from "./details";

/** Keep unsent edits scoped to the active form, even when switching conversations. */
export function useTripDetails(callId: string, context: TripContext | undefined, days: number) {
  const [edit, setEdit] = useState<{ id: string; data: DetailFields }>();
  const fields = edit?.id === callId ? edit.data : detailFields(context);
  const change = (patch: Partial<DetailFields>) =>
    setEdit({ id: callId, data: { ...fields, ...patch } });
  return { fields, change, ...detailChanges(context, fields, days) };
}

const input = "mt-1 block min-h-10 w-full min-w-0 rounded-lg border border-ink-200 bg-white px-2.5 py-2 text-sm tabular-nums text-ink-900 outline-none focus:border-sun-500 focus:ring-2 focus:ring-sun-500/20 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100";
const label = "min-w-0 text-xs font-medium text-ink-600 dark:text-ink-300";

export function DetailEditor({ model, disabled }: {
  model: ReturnType<typeof useTripDetails>;
  disabled: boolean;
}) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const { fields, change, error } = model;
  const { adults, children, budget, ignore } = fields;
  const travel = timeSummary(fields);
  const party = [
    adults + " 位成人",
    Number(children) > 0 && children + " 名儿童",
    validBudget(budget) && "总预算 ¥" + Number(budget).toLocaleString("zh-CN"),
  ].filter(Boolean).join(" · ");

  return (
    <div className="rounded-xl border border-ink-100 bg-ink-50/60 dark:border-ink-700 dark:bg-ink-800/40">
      <button type="button" aria-expanded={open} aria-controls={id} disabled={disabled}
        aria-label={(open ? "收起出行条件" : "调整出行条件") + "，" + party + (travel ? "，" + travel : "")}
        onClick={() => setOpen(!open)}
        className="flex w-full items-center justify-between gap-2 rounded-xl px-3 py-3 text-left text-sm focus-visible:outline-sun-500">
        <span className="min-w-0 space-y-1.5">
          <span className="flex items-center gap-2 font-medium">
            <UsersRound aria-hidden size={15} className="shrink-0 text-sun-500" />{party}
          </span>
          <span className="flex items-center gap-2 text-xs tabular-nums text-ink-500 dark:text-ink-300">
            <Clock3 aria-hidden size={15} className="shrink-0" />{travel || "可填写到离时间和总预算"}
          </span>
          {ignore && <span className="block text-xs text-sun-700 dark:text-sun-300">本次忽略长期偏好</span>}
        </span>
        <span className="flex shrink-0 items-center gap-0.5 text-xs font-medium text-sun-700 dark:text-sun-300">
          {open ? "收起" : "调整"}<ChevronDown aria-hidden size={15} className={open ? "rotate-180" : ""} />
        </span>
      </button>
      <fieldset id={id} hidden={!open} disabled={disabled} className="min-w-0 border-t border-ink-100 p-3 dark:border-ink-700">
        <legend className="sr-only">本次出行条件</legend>
        <div className="grid grid-cols-2 gap-3">
          <label className={label}>首日抵达
            <input type="time" className={input} value={fields.arrival_time}
              onChange={(e) => change({ arrival_time: e.target.value })} />
          </label>
          <label className={label}>最后一天离开
            <input type="time" className={input} value={fields.departure_time}
              onChange={(e) => change({ departure_time: e.target.value })} />
          </label>
          <label className={label}>成人
            <input type="number" inputMode="numeric" {...PARTY_LIMITS.adults} className={input}
              value={adults} onChange={(e) => change({ adults: e.target.value })} />
          </label>
          <label className={label}>儿童
            <input type="number" inputMode="numeric" {...PARTY_LIMITS.children} className={input}
              value={children} onChange={(e) => change({ children: e.target.value })} />
          </label>
          <label className={label + " col-span-2"}>同行总预算（元，不含往返交通）
            <input type="text" inputMode="decimal" className={input} placeholder="可留空"
              value={budget} onChange={(e) => change({ budget: e.target.value })} />
          </label>
        </div>
        <label className="mt-3 flex cursor-pointer items-center gap-2 text-sm">
          <input type="checkbox" className="h-4 w-4 accent-sun-600" checked={ignore}
            onChange={(e) => change({ ignore: e.target.checked })} />
          本次忽略长期偏好
        </label>
        <p className="mt-1.5 text-xs leading-5 text-ink-500 dark:text-ink-300">
          时间按目的地当地时间填写。这里的修改只对本次行程生效。
        </p>
      </fieldset>
      {error && <p role="alert" className="px-3 pb-3 text-xs text-red-700 dark:text-red-300">{error}</p>}
    </div>
  );
}

export function PlanWindow({ requirement }: { requirement: TravelRequirement }) {
  const times = timeSummary(requirement);
  if (!times) return null;
  return (
    <p className="mt-1.5 flex items-center gap-1.5 text-xs font-medium tabular-nums text-ink-600 dark:text-ink-200">
      <Clock3 size={13} aria-hidden className="shrink-0" />{times}
    </p>
  );
}
