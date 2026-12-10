import { lazy, Suspense, useState } from "react";
import clsx from "clsx";
import {
  BedDouble,
  Car,
  ChevronDown,
  ChevronUp,
  CloudRain,
  Download,
  Clock,
  Database,
  Footprints,
  GitCompareArrows,
  ListOrdered,
  Loader2,
  Map as MapIcon,
  MapPin,
  Navigation,
  Pin,
  RefreshCw,
  Share2,
  Ticket,
  Wallet,
  X,
} from "lucide-react";
import type { CandidateOption, TimeSlot, TravelPlanDraft, WorkerName } from "@/api/types";
import { api } from "@/api/client";
import { useChat } from "@/store/chat";
import { DAY_COLORS, pointForTitle, pointIndex } from "@/lib/places";
import { budgetStatus, estimateCost } from "@/lib/cost";
import { PERIOD_LABELS, WORKER_LABELS, formatDate, money, splitNotes, weatherIcon } from "@/lib/format";
import { amapNavUrl, buildGpx, buildIcs, buildKml, buildRoadbookHtml, downloadTextFile, printRoadbook } from "@/lib/export";

const PlanMap = lazy(() => import("./PlanMap").then((m) => ({ default: m.PlanMap })));

type Tab = "timeline" | "map" | "sources";

const PERIOD_STYLES = {
  morning: "bg-amber-100 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300",
  lunch: "bg-emerald-100 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300",
  afternoon: "bg-sky-100 text-sky-700 dark:bg-sky-500/15 dark:text-sky-300",
  late_afternoon: "bg-orange-100 text-orange-700 dark:bg-orange-500/15 dark:text-orange-300",
  evening: "bg-violet-100 text-violet-700 dark:bg-violet-500/15 dark:text-violet-300",
  night: "bg-indigo-100 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300",
};

const isFree = (slot: TimeSlot) => slot.title.endsWith("自由活动") || slot.title.startsWith("自由安排");

function Slot({
  slot,
  first,
  destination,
  point,
  onReplace,
  onLocate,
  pinned,
  options,
  onTogglePin,
  onSelectOption,
  onRemove,
  disabled,
}: {
  slot: TimeSlot;
  first: boolean;
  destination: string;
  point?: { lat: number; lng: number };
  onReplace?: () => void;
  onLocate?: () => void;
  pinned: boolean;
  options: CandidateOption[];
  onTogglePin?: () => void;
  onSelectOption?: (optionId: string) => void;
  onRemove?: () => void;
  disabled?: boolean;
}) {
  const cost = money(slot.estimated_cost);
  return (
    <li className="group relative pl-6">
      <span className="absolute left-0 top-1.5 h-2.5 w-2.5 rounded-full border-2 border-white bg-ink-300 ring-2 ring-ink-100 dark:border-ink-900 dark:ring-ink-800" />
      {slot.travel_minutes != null && (
        <p className="mb-1.5 flex items-center gap-1 text-xs text-ink-400">
          {slot.travel_mode === "walk" ? <Footprints className="h-3.5 w-3.5" /> : <Car className="h-3.5 w-3.5" />}{" "}
          {first ? "从住处出发" : slot.travel_mode === "walk" ? "步行" : "路上"}约 {slot.travel_minutes} 分钟
        </p>
      )}
      <div className="flex items-start gap-2">
        <span className={clsx("mt-0.5 shrink-0 rounded-md px-1.5 py-0.5 text-[11px] font-medium", PERIOD_STYLES[slot.period])}>
          {PERIOD_LABELS[slot.period]}
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-start justify-between gap-2">
            <p className="font-medium leading-6">{slot.title}</p>
            {!isFree(slot) && (
              <div className="flex shrink-0 flex-wrap items-center justify-end gap-1">
                <a
                  href={amapNavUrl(slot.title, destination, point)}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs text-ink-400 transition hover:bg-sun-50 hover:text-sun-700 dark:hover:bg-sun-500/10"
                  title="在高德地图中导航"
                >
                  <Navigation className="h-3 w-3" />导航
                </a>
                {onLocate && (
                  <button
                    onClick={onLocate}
                    className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs text-ink-400 transition hover:bg-sun-50 hover:text-sun-700 dark:hover:bg-sun-500/10"
                    title="在地图中定位这处地点"
                  >
                    <MapPin className="h-3 w-3" />定位
                  </button>
                )}
                {onReplace && (
                  <button
                    onClick={onReplace}
                    className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs text-ink-400 opacity-100 transition hover:bg-sun-50 hover:text-sun-700 sm:opacity-0 sm:group-hover:opacity-100 dark:hover:bg-sun-500/10"
                    title="让 AI 重新安排这个地点"
                  >
                    <RefreshCw className="h-3 w-3" />让AI重排
                  </button>
                )}
                {onTogglePin && (
                  <button
                    onClick={onTogglePin}
                    aria-pressed={pinned}
                    className={clsx("inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs", pinned ? "text-sun-700 dark:text-sun-300" : "text-ink-400 hover:text-sun-700")}
                    title={pinned ? "取消钉住" : "钉住此地点"}
                  >
                    <Pin className="h-3 w-3" />{pinned ? "已钉住" : "钉住"}
                  </button>
                )}
                {onSelectOption && (
                  <select
                    aria-label={`为${slot.title}秒换备选`}
                    className="max-w-36 rounded-md border border-ink-200 bg-white px-1.5 py-1 text-xs text-ink-500 disabled:opacity-50 dark:border-ink-700 dark:bg-ink-800"
                    value=""
                    disabled={disabled || pinned || !options.length}
                    onChange={(event) => {
                      const optionId = event.target.value;
                      if (optionId) onSelectOption(optionId);
                    }}
                  >
                    <option value="">⚡ 秒换备选</option>
                    {options.map((option) => <option key={option.id} value={option.id}>{option.name}</option>)}
                  </select>
                )}
                {onRemove && (
                  <button
                    onClick={onRemove}
                    disabled={disabled || pinned}
                    title={pinned ? "已钉住，不能删除" : "删除此时段"}
                    aria-label={`删除${slot.title}`}
                    className="rounded-md px-1.5 py-0.5 text-xs text-ink-400 hover:bg-red-50 hover:text-red-600 disabled:cursor-not-allowed disabled:opacity-30 dark:hover:bg-red-500/10"
                  >
                    ✕
                  </button>
                )}
              </div>
            )}
          </div>
          <p className="mt-0.5 text-sm leading-6 text-ink-500 dark:text-ink-300">{slot.description}</p>
          {(slot.opening_window || cost) && (
            <div className="mt-1.5 flex flex-wrap gap-3 text-xs text-ink-400">
              {slot.opening_window && (
                <span className="flex items-center gap-1">
                  <Clock className="h-3.5 w-3.5" /> {slot.opening_window}
                </span>
              )}
              {cost && (
                <span className="flex items-center gap-1">
                  <Ticket className="h-3.5 w-3.5" /> {cost}
                  {slot.period === "evening" || slot.period === "lunch" ? " / 人" : ""}
                </span>
              )}
            </div>
          )}
        </div>
      </div>
    </li>
  );
}

function CostCard({ plan }: { plan: TravelPlanDraft }) {
  const cost = estimateCost(plan);
  if (!cost.total && !cost.unknown) return null;
  const budget = plan.requirement.budget;
  const over = budget ? cost.total - budget : 0;
  const rows = [
    { label: "门票", value: cost.tickets },
    { label: "餐饮", value: cost.meals },
    { label: `住宿 · ${cost.nights} 晚`, value: cost.hotel },
  ];
  return (
    <div className="card p-4">
      <div className="flex items-baseline justify-between">
        <p className="flex items-center gap-1.5 text-sm font-medium">
          <Wallet className="h-4 w-4 text-sun-500" /> 费用估算
        </p>
        <p className="font-display text-xl font-semibold">¥{Math.round(cost.total).toLocaleString()}</p>
      </div>
      {budget ? (
        <p className={clsx("mt-1 text-right text-xs", over > 0 ? "text-red-500" : "text-moss-600 dark:text-moss-400")}>
          预算 ¥{Math.round(budget).toLocaleString()} · {budgetStatus(cost, budget)}
        </p>
      ) : null}
      <div className="mt-3 grid grid-cols-3 gap-2 text-center">
        {rows.map((row) => (
          <div key={row.label} className="rounded-xl bg-ink-50 px-2 py-2 dark:bg-ink-800">
            <p className="text-[11px] text-ink-400">{row.label}</p>
            <p className="text-sm font-semibold">¥{Math.round(row.value).toLocaleString()}</p>
          </div>
        ))}
      </div>
      <p className="mt-2 text-[11px] leading-4 text-ink-400">
        按 {cost.people} 人计，住宿按一间房；不含城际交通和市内打车
        {cost.unknown && !budget ? `，另有 ${cost.unknown} 处没有价格数据` : ""}。价格来自数据快照，仅供参考。
      </p>
    </div>
  );
}

function Timeline({
  plan,
  onFocus,
  onFocusStop,
  onRevise,
  onMutate,
  pinnedTitles,
  onTogglePin,
  mutating,
}: {
  plan: TravelPlanDraft;
  onFocus: (day: number) => void;
  onFocusStop: (day: number, name: string) => void;
  onRevise?: (request: string) => void;
  onMutate?: (action: string, payload: Record<string, unknown>) => void;
  pinnedTitles: Set<string>;
  onTogglePin?: (title: string) => void;
  mutating: boolean;
}) {
  const hotel = splitNotes(plan.itinerary[0]?.notes || []).hotel;
  const places = pointIndex(plan);
  return (
    <div className="space-y-4">
      <CostCard plan={plan} />
      {hotel && (
        <div className="flex gap-3 rounded-2xl bg-ink-50 p-4 dark:bg-ink-800">
          <BedDouble className="mt-0.5 h-5 w-5 shrink-0 text-ink-500" />
          <div className="text-sm">
            <p className="font-medium">{hotel.split("。")[0]}</p>
            <p className="mt-0.5 text-ink-500 dark:text-ink-300">{hotel.split("。").slice(1).join("。")}</p>
          </div>
        </div>
      )}
      {plan.itinerary.map((day) => {
        const { weather, other } = splitNotes(day.notes);
        const color = DAY_COLORS[(day.day - 1) % DAY_COLORS.length];
        return (
          <section key={day.day} className="card overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-ink-100 px-4 py-3 dark:border-ink-800">
              <button className="flex min-w-0 flex-1 items-center gap-3 text-left" onClick={() => onFocus(day.day)} title="在地图上查看这一天">
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl font-display font-semibold text-white" style={{ background: color }}>
                  {day.day}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="font-semibold">第 {day.day} 天</p>
                  <p className="text-xs text-ink-400">{formatDate(day.date)}</p>
                </div>
                {weather && (
                  <span className="flex max-w-[50%] items-center gap-1.5 rounded-full bg-ink-50 px-2.5 py-1 text-xs text-ink-600 dark:bg-ink-800 dark:text-ink-200">
                    <span>{weatherIcon(weather)}</span>
                    <span className="truncate">{weather.split("；")[0]}</span>
                  </span>
                )}
              </button>
              {onMutate && (
                <div className="flex flex-wrap items-center justify-end gap-1">
                  <button className="btn-ghost h-8 px-2 text-xs" title="与前一天交换行程" disabled={mutating || day.day <= 1}
                    onClick={() => onMutate("swap_days", { day_a: day.day, day_b: day.day - 1 })}>
                    <ChevronUp className="h-3.5 w-3.5" />
                  </button>
                  <button className="btn-ghost h-8 px-2 text-xs" title="与后一天交换行程" disabled={mutating || day.day >= plan.itinerary.length}
                    onClick={() => onMutate("swap_days", { day_a: day.day, day_b: day.day + 1 })}>
                    <ChevronDown className="h-3.5 w-3.5" />
                  </button>
                  <button className="btn-ghost h-8 gap-1 px-2 text-xs" disabled={mutating}
                    onClick={() => onMutate("plan_b_indoor", { day: day.day, pinned_titles: [...pinnedTitles] })}>
                    <CloudRain className="h-3.5 w-3.5" />雨天室内
                  </button>
                  <button className="btn-ghost h-8 gap-1 px-2 text-xs" disabled={mutating}
                    onClick={() => onMutate("plan_b_halfday", { day: day.day, pinned_titles: [...pinnedTitles] })}>
                    <Clock className="h-3.5 w-3.5" />改半天
                  </button>
                </div>
              )}
            </div>
            <ol className="space-y-5 border-l-0 px-4 py-4">
              {day.slots.map((slot, index) => (
                <Slot
                  key={`${slot.period}-${slot.title}`}
                  slot={slot}
                  first={index === 0}
                  destination={plan.requirement.destination}
                  point={pointForTitle(places, slot.title)}
                  onLocate={!isFree(slot) ? () => onFocusStop(day.day, slot.title) : undefined}
                  onReplace={onRevise && (() => onRevise(`把${slot.title}换成别的`))}
                  pinned={pinnedTitles.has(slot.title)}
                  options={(() => {
                    const worker = slot.period === "lunch" || slot.period === "evening" ? "food" : "attractions";
                    const used = new Set(plan.itinerary.flatMap((item) => item.slots.map((existing) => existing.title)));
                    return plan.worker_results.filter((result) => result.worker === worker).flatMap((result) => result.options)
                      .filter((option) => !used.has(option.name) && option.name !== slot.title);
                  })()}
                  onTogglePin={onTogglePin && (() => onTogglePin(slot.title))}
                  onSelectOption={onMutate && ((optionId) => onMutate("replace_slot", { day: day.day, slot_index: index, option_id: optionId, pinned_titles: [...pinnedTitles] }))}
                  onRemove={onMutate && (() => onMutate("remove_slot", { day: day.day, slot_index: index, pinned_titles: [...pinnedTitles] }))}
                  disabled={mutating}
                />
              ))}
            </ol>
            {other.length > 0 && <p className="border-t border-ink-100 px-4 py-2.5 text-xs text-ink-400 dark:border-ink-800">{other.join(" ")}</p>}
          </section>
        );
      })}
    </div>
  );
}

const STATUS_TEXT: Record<string, string> = {
  completed: "完成",
  partial: "部分可用",
  unavailable: "不可用",
  failed: "失败",
};

function localizedSummary(summary: string): string {
  if (summary === "Domain subagent execution failed.") return "领域子 Agent 执行失败。";
  const candidates = summary.match(/^(\d+) evidence-governed candidates? retained\.$/);
  if (candidates) return `已核验 ${candidates[1]} 个候选`;
  const evidence = summary.match(/^(\d+) evidence items? retained; no evidence-bound claims retained\.$/);
  if (evidence) return `保留 ${evidence[1]} 条证据，未保留有证据支持的结论`;
  if (summary === "No evidence-governed claims retained.") return "未保留有证据支持的结论";
  return summary;
}

function Sources({ plan }: { plan: TravelPlanDraft }) {
  return (
    <div className="space-y-3">
      {plan.worker_results.map((result) => (
        <details key={result.worker} className="card group p-4">
          <summary className="flex cursor-pointer list-none items-center justify-between">
            <span className="font-medium">{WORKER_LABELS[result.worker as WorkerName] || result.worker}</span>
            <span className="flex items-center gap-2 text-xs text-ink-400">
              {result.options.length} 个候选 · {result.evidence.length} 条证据
              <span
                className={clsx(
                  "rounded-full px-2 py-0.5",
                  result.status === "completed" ? "bg-moss-500/10 text-moss-600" : "bg-amber-100 text-amber-700",
                )}
              >
                {STATUS_TEXT[result.status] || result.status}
              </span>
            </span>
          </summary>
          <p className="mt-3 text-sm text-ink-500 dark:text-ink-300">{localizedSummary(result.summary)}</p>
          <ul className="mt-3 space-y-2">
            {result.evidence.slice(0, 6).map((item, index) => (
              <li key={index} className="rounded-lg bg-ink-50 p-2.5 text-xs leading-5 text-ink-500 dark:bg-ink-800 dark:text-ink-300">
                <span className="font-medium text-ink-700 dark:text-ink-100">{item.source}</span>
                {item.is_mock && <span className="ml-1 text-amber-600">（模拟资料）</span>}
                <br />
                {item.content.slice(0, 160)}
              </li>
            ))}
          </ul>
        </details>
      ))}
      <p className="px-1 text-xs leading-5 text-ink-400">
        地点数据来自 ChinaTravel 数据集快照（CC BY 4.0），天气来自 Open-Meteo，路程来自高德与交通图谱。价格和营业时间以实际为准。
      </p>
    </div>
  );
}

function toMarkdown(plan: TravelPlanDraft): string {
  const lines = [`# ${plan.requirement.destination} ${plan.requirement.days} 日行程`, ""];
  for (const day of plan.itinerary) {
    lines.push(`## 第${day.day}天 · ${day.date}`);
    for (const note of day.notes) lines.push(`- ${note}`);
    for (const slot of day.slots) lines.push(`- **${PERIOD_LABELS[slot.period]}**：${slot.title}。${slot.description}`);
    lines.push("");
  }
  return lines.join("\n");
}

export function PlanPanel({ plan, onClose, readOnly = false }: { plan: TravelPlanDraft; onClose?: () => void; readOnly?: boolean }) {
  const { notify, send, busy, token, currentId, updateActivePlan } = useChat();
  // 一键修改：替用户发出修改请求，走对话理解 → 记下约束 → 确认后重新规划。
  const revise = (request: string) => {
    if (busy) return;
    send(request);
    if (window.innerWidth < 1280) onClose?.();
  };
  const [tab, setTab] = useState<Tab>("timeline");
  const [focusDay, setFocusDay] = useState<number | null>(null);
  const [focusStop, setFocusStop] = useState<{ day: number; name: string } | null>(null);
  const [exportOpen, setExportOpen] = useState(false);
  const [sharing, setSharing] = useState(false);
  const [mutating, setMutating] = useState(false);
  const [pinnedTitles, setPinnedTitles] = useState<Set<string>>(() => new Set());
  const [compareOpen, setCompareOpen] = useState(false);
  const [comparing, setComparing] = useState(false);
  const [variants, setVariants] = useState<{ label: string; plan: TravelPlanDraft }[]>([]);
  const req = plan.requirement;
  const filename = req.destination.replace(/[\\/:*?"<>|\s]+/g, "-") || "waypoint";

  const applyMutation = async (action: string, payload: Record<string, unknown>) => {
    if (mutating) return;
    setMutating(true);
    try {
      const updated = await api.mutatePlan(plan, action, payload, currentId || undefined);
      updateActivePlan(updated);
    } catch (error) {
      notify((error as Error).message || "行程修改失败", true);
    } finally {
      setMutating(false);
    }
  };

  const openComparison = async () => {
    setCompareOpen(true);
    setComparing(true);
    try {
      const [budget, relaxed] = await Promise.all([
        api.planVariant(plan, "budget"),
        api.planVariant(plan, "relaxed"),
      ]);
      setVariants([
        { label: budget.label, plan: budget.variant },
        { label: relaxed.label, plan: relaxed.variant },
      ]);
    } catch (error) {
      notify((error as Error).message || "生成方案失败", true);
      setCompareOpen(false);
    } finally {
      setComparing(false);
    }
  };

  const adoptVariant = async (variant: TravelPlanDraft, label: string) => {
    setMutating(true);
    try {
      const updated = await api.mutatePlan(plan, "replace_plan", { plan: variant }, currentId || undefined);
      updateActivePlan(updated);
      setCompareOpen(false);
      notify(`已采用${label}`);
    } catch (error) {
      notify((error as Error).message || "采用方案失败", true);
    } finally {
      setMutating(false);
    }
  };

  const sharePlan = async () => {
    if (sharing) return;
    setSharing(true);
    try {
      const share = await api.createShare({
        title: `${req.destination} · ${req.days} 天行程`,
        plan,
        conversation_id: currentId || undefined,
      });
      await navigator.clipboard.writeText(`${window.location.origin}${share.share_url}`);
      notify("已复制只读分享链接");
    } catch (error) {
      notify((error as Error).message || "分享链接复制失败", true);
    } finally {
      setSharing(false);
    }
  };

  const exportAction = async (action: string) => {
    setExportOpen(false);
    if (action === "markdown") {
      try {
        await navigator.clipboard.writeText(toMarkdown(plan));
        notify("已复制行程");
      } catch {
        notify("复制失败", true);
      }
    } else if (action === "html") {
      downloadTextFile(`${filename}-路书.html`, buildRoadbookHtml(plan), "text/html;charset=utf-8");
    } else if (action === "print") {
      printRoadbook(plan);
    } else if (action === "ics") {
      downloadTextFile(`${filename}.ics`, buildIcs(plan), "text/calendar;charset=utf-8");
    } else if (action === "gpx") {
      downloadTextFile(`${filename}.gpx`, buildGpx(plan), "application/gpx+xml;charset=utf-8");
    } else if (action === "kml") {
      downloadTextFile(`${filename}.kml`, buildKml(plan), "application/vnd.google-earth.kml+xml;charset=utf-8");
    }
  };

  const tabs: { id: Tab; label: string; icon: typeof MapIcon }[] = [
    { id: "timeline", label: "行程", icon: ListOrdered },
    { id: "map", label: "地图", icon: MapIcon },
    { id: "sources", label: "依据", icon: Database },
  ];

  return (
    <>
    <aside className="flex h-full w-full flex-col bg-[#fbfaf7] dark:bg-ink-900">
      <header className="flex items-start gap-3 border-b border-ink-100 px-5 py-4 dark:border-ink-800">
        <div className="min-w-0 flex-1">
          <p className="text-xs uppercase tracking-widest text-sun-600 dark:text-sun-400">{readOnly ? "只读分享" : "行程草稿"}</p>
          <h2 className="mt-0.5 truncate font-display text-xl font-semibold">
            {req.destination} · {req.days} 天
          </h2>
          <p className="text-xs text-ink-400">
            {formatDate(req.departure_date)} 出发
            {req.styles.length ? ` · ${req.styles.join("、")}` : ""}
          </p>
        </div>
        <div className="relative flex shrink-0 items-center gap-1">
          {token && !readOnly && (
            <button className="btn-ghost h-9 gap-1 px-2 text-xs" onClick={sharePlan} disabled={sharing} title="创建只读分享链接">
              <Share2 className="h-4 w-4" />分享
            </button>
          )}
          {!readOnly && (
            <button className="btn-ghost h-9 gap-1 px-2 text-xs" onClick={() => void openComparison()} disabled={comparing} title="比较当前方案与轻松版、省钱版">
              {comparing ? <Loader2 className="h-4 w-4 animate-spin" /> : <GitCompareArrows className="h-4 w-4" />}
              方案对比
            </button>
          )}
          <button
            className="btn-ghost h-9 gap-1 px-2 text-xs"
            aria-expanded={exportOpen}
            aria-haspopup="menu"
            onClick={() => setExportOpen((open) => !open)}
          >
            <Download className="h-4 w-4" />导出
          </button>
          {exportOpen && (
            <div role="menu" className="absolute right-0 top-full z-20 mt-2 w-52 overflow-hidden rounded-xl border border-ink-100 bg-white p-1 shadow-float dark:border-ink-700 dark:bg-ink-800">
              {[
                ["markdown", "复制 Markdown"],
                ["html", "导出离线 HTML 路书"],
                ["print", "打印 / 导出 PDF"],
                ["ics", "导出日历 (.ics)"],
                ["gpx", "导出 GPX 轨迹"],
                ["kml", "导出 KML 轨迹"],
              ].map(([action, label]) => (
                <button
                  key={action}
                  role="menuitem"
                  onClick={() => void exportAction(action)}
                  className="block w-full rounded-lg px-3 py-2 text-left text-sm text-ink-700 hover:bg-ink-50 dark:text-ink-100 dark:hover:bg-ink-700"
                >
                  {label}
                </button>
              ))}
            </div>
          )}
          {onClose && <button className="btn-ghost h-9 w-9 p-0" onClick={onClose} aria-label="关闭行程"><X className="h-4 w-4" /></button>}
        </div>
      </header>

      <div className="flex gap-1 px-5 pt-3">
        {tabs.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            onClick={() => setTab(id)}
            className={clsx(
              "flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition",
              tab === id ? "bg-ink-900 text-white dark:bg-white dark:text-ink-900" : "text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800",
            )}
          >
            <Icon className="h-4 w-4" /> {label}
          </button>
        ))}
      </div>

      <div className="scrollbar-thin flex-1 overflow-y-auto p-5">
        {tab === "timeline" && (
          <Timeline
            plan={plan}
            onRevise={readOnly ? undefined : revise}
            onMutate={readOnly ? undefined : (action, payload) => void applyMutation(action, payload)}
            pinnedTitles={pinnedTitles}
            onTogglePin={readOnly ? undefined : (title) => setPinnedTitles((previous) => {
              const next = new Set(previous);
              if (next.has(title)) next.delete(title);
              else next.add(title);
              return next;
            })}
            mutating={mutating}
            onFocus={(day) => {
              setFocusDay(day);
              setFocusStop(null);
              setTab("map");
            }}
            onFocusStop={(day, name) => {
              setFocusDay(day);
              setFocusStop({ day, name });
              setTab("map");
            }}
          />
        )}
        {tab === "map" && (
          <div className="flex h-full min-h-[420px] flex-col gap-3">
            <div className="flex flex-wrap gap-1.5">
              <button className={clsx("chip py-1 text-xs", focusDay === null && "chip-active")} onClick={() => { setFocusDay(null); setFocusStop(null); }}>
                全部
              </button>
              {plan.itinerary.map((day) => (
                <button
                  key={day.day}
                  className={clsx("chip py-1 text-xs", focusDay === day.day && "chip-active")}
                  onClick={() => { setFocusDay(day.day); setFocusStop(null); }}
                >
                  <span className="h-2 w-2 rounded-full" style={{ background: DAY_COLORS[(day.day - 1) % DAY_COLORS.length] }} />第{day.day}天
                </button>
              ))}
            </div>
            <div className="min-h-0 flex-1">
              <Suspense fallback={<div className="skeleton h-full w-full rounded-2xl" />}>
                <PlanMap plan={plan} focusDay={focusDay} focusStop={focusStop} readOnly={readOnly} />
              </Suspense>
            </div>
          </div>
        )}
        {tab === "sources" && <Sources plan={plan} />}
      </div>
    </aside>
    {compareOpen && (
      <div className="fixed inset-0 z-[1200] flex items-center justify-center bg-ink-950/50 p-4" role="dialog" aria-modal="true" aria-labelledby="plan-compare-title">
        <div className="max-h-[90vh] w-full max-w-6xl overflow-y-auto rounded-2xl bg-white p-5 shadow-float dark:bg-ink-900">
          <div className="mb-4 flex items-start justify-between gap-3">
            <div>
              <h3 id="plan-compare-title" className="text-lg font-semibold">方案对比</h3>
              <p className="mt-1 text-xs text-ink-400">在当前行程、省钱版和轻松版之间比较费用与每日安排。</p>
            </div>
            <button className="btn-ghost h-9 w-9 p-0" onClick={() => setCompareOpen(false)} aria-label="关闭方案对比"><X className="h-4 w-4" /></button>
          </div>
          {comparing ? (
            <div className="flex items-center justify-center gap-2 py-16 text-sm text-ink-400"><Loader2 className="h-4 w-4 animate-spin" />正在生成替代方案…</div>
          ) : (
            <div className="grid gap-3 md:grid-cols-3">
              {[{ label: "当前方案", plan }, ...variants].map((entry) => {
                const cost = estimateCost(entry.plan);
                const travel = entry.plan.itinerary.reduce((total, day) => total + day.slots.reduce((sum, slot) => sum + (slot.travel_minutes || 0), 0), 0);
                return (
                  <section key={entry.label} className="rounded-xl border border-ink-100 p-4 dark:border-ink-700">
                    <h4 className="font-semibold">{entry.label}</h4>
                    <dl className="mt-3 grid grid-cols-2 gap-2 text-sm">
                      <div className="rounded-lg bg-ink-50 p-2 dark:bg-ink-800"><dt className="text-xs text-ink-400">预计费用</dt><dd className="mt-1 font-medium">¥{Math.round(cost.total).toLocaleString()}</dd></div>
                      <div className="rounded-lg bg-ink-50 p-2 dark:bg-ink-800"><dt className="text-xs text-ink-400">路上时间</dt><dd className="mt-1 font-medium">{travel} 分钟</dd></div>
                    </dl>
                    <div className="mt-3 space-y-2">
                      {entry.plan.itinerary.map((day) => {
                        const stops = day.slots.filter((slot) => !isFree(slot)).map((slot) => slot.title);
                        return <div key={day.day} className="text-xs"><p className="font-medium">第{day.day}天 · {stops.length} 站</p><p className="mt-0.5 line-clamp-2 text-ink-500 dark:text-ink-300">{stops.join("、") || "自由安排"}</p></div>;
                      })}
                    </div>
                    <button className="btn-accent mt-4 w-full justify-center" disabled={mutating || entry.label === "当前方案"}
                      onClick={() => void adoptVariant(entry.plan, entry.label)}>
                      {mutating && entry.label !== "当前方案" ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
                      {entry.label === "当前方案" ? "当前采用" : "采用此方案"}
                    </button>
                  </section>
                );
              })}
            </div>
          )}
        </div>
      </div>
    )}
    </>
  );
}
