import type { TravelRequirement } from "@/api/types";

export const STYLE_PRESETS = ["特种兵", "标准", "慢游", "吃货", "亲子", "银发"] as const;
type TravelStyle = (typeof STYLE_PRESETS)[number];

export const PARTY_LIMITS = {
  adults: { min: 1, max: 30 },
  children: { min: 0, max: 20 },
} as const;

/** Only overrides are sent, so a suggested default never masks a saved preference. */
export type TripDetails = Partial<
  Pick<TravelRequirement, "arrival_time" | "departure_time" | "adults" | "children" | "budget">
> & { use_preferences?: boolean; style?: TravelStyle };

export type TripContext = TripDetails & { styles?: string[] };

const clock = /^(?:[01]\d|2[0-3]):[0-5]\d$/;

function validCount(n: unknown, group: keyof typeof PARTY_LIMITS): n is number {
  const { min, max } = PARTY_LIMITS[group];
  return typeof n === "number" && Number.isInteger(n) && n >= min && n <= max;
}

function positiveAmount(n: unknown): n is number {
  return typeof n === "number" && Number.isFinite(n) && n > 0;
}

export function readTripContext(raw: unknown): TripContext | undefined {
  if (!raw || typeof raw !== "object") return;
  const data = raw as Record<string, unknown>;
  const result: TripContext = {};
  for (const key of ["arrival_time", "departure_time"] as const) {
    const value = data[key];
    if (typeof value === "string" && clock.test(value)) result[key] = value;
  }
  if (validCount(data.adults, "adults")) result.adults = data.adults;
  if (validCount(data.children, "children")) result.children = data.children;
  if (positiveAmount(data.budget)) result.budget = data.budget;
  if (Array.isArray(data.styles)) result.styles = data.styles.filter((s) => typeof s === "string");
  const preset = STYLE_PRESETS.find((style) => style === data.style);
  if (preset) result.style = preset;
  if (data.use_preferences === false) result.use_preferences = false;
  return Object.keys(result).length ? result : undefined;
}

export function defaultStyle(styles: string[] = []): TravelStyle | undefined {
  for (const style of styles) {
    if (style === "标准") return "标准";
    if (/慢游|轻松|悠闲|休闲|舒缓|慢节奏/.test(style)) return "慢游";
    if (/特种兵|紧凑|高强度/.test(style)) return "特种兵";
    if (/美食|吃货/.test(style)) return "吃货";
    if (/亲子/.test(style)) return "亲子";
    if (/银发/.test(style)) return "银发";
  }
  return undefined;
}

export function detailFields(context?: TripContext) {
  return {
    arrival_time: context?.arrival_time ?? "",
    departure_time: context?.departure_time ?? "",
    adults: String(context?.adults ?? 1),
    children: String(context?.children ?? 0),
    budget: String(context?.budget ?? ""),
    style: context?.style ?? defaultStyle(context?.styles),
    ignore: context?.use_preferences === false,
  };
}

export type DetailFields = ReturnType<typeof detailFields>;

export function validBudget(value: string) {
  return /^\d+(\.\d{1,2})?$/.test(value) && positiveAmount(Number(value));
}

export function detailChanges(
  context: TripContext | undefined,
  fields: DetailFields,
  days: number,
): { details?: TripDetails; error?: string } {
  const before = detailFields(context);
  const { arrival_time, departure_time, style, budget, ignore } = fields;
  if ((arrival_time && !clock.test(arrival_time)) || (departure_time && !clock.test(departure_time))) {
    return { error: "请使用 24 小时制填写抵达和离开时间。" };
  }
  if (days === 1 && arrival_time && departure_time && arrival_time >= departure_time) {
    return { error: "当天往返时，离开时间要晚于抵达时间。" };
  }
  const details: TripDetails = {};
  for (const group of ["adults", "children"] as const) {
    const count = Number(fields[group]);
    if (!/^\d+$/.test(fields[group]) || !validCount(count, group)) {
      const { min, max } = PARTY_LIMITS[group];
      const label = group === "adults" ? "成人" : "儿童";
      return { error: `${label}须为 ${min} 至 ${max} 人。` };
    }
    if (count !== Number(before[group])) details[group] = count;
  }
  if (budget && budget !== before.budget && !validBudget(budget)) {
    return { error: "总预算须大于 0，最多保留两位小数。" };
  }
  if (before.arrival_time !== arrival_time) details.arrival_time = arrival_time || null;
  if (before.departure_time !== departure_time) details.departure_time = departure_time || null;
  if (Number(before.budget) !== Number(budget)) details.budget = budget ? Number(budget) : null;
  if (style && style !== before.style) details.style = style;
  if (before.ignore !== ignore) details.use_preferences = !ignore;
  return Object.keys(details).length ? { details } : {};
}

export function timeSummary(times: Pick<TripDetails, "arrival_time" | "departure_time">) {
  return [
    times.arrival_time && times.arrival_time + " 抵达",
    times.departure_time && times.departure_time + " 离开",
  ].filter(Boolean).join(" · ");
}

/** Replay a successful answer only. A failed attempt must remain editable. */
export function confirmedContext(base: TripContext | undefined, changes: unknown) {
  return changes && typeof changes === "object" ? readTripContext({ ...base, ...changes }) : base;
}

export function confirmedLabels(context: TripContext | undefined): string[] {
  if (!context) return [];
  const labels: string[] = [];
  const travel = timeSummary(context);
  if (travel) labels.push(travel);
  if (context.adults) labels.push(context.adults + " 位成人");
  if (context.children) labels.push(context.children + " 名儿童");
  labels.push(...budgetLabels(context.budget));
  if (context.style) labels.push(context.style);
  if (context.use_preferences === false) labels.push("本次忽略长期偏好");
  return labels;
}

const budgetPrefix = "预算 ¥";

/** The chat store retains its public revision list for consumers outside TripCard. */
export function budgetLabels(budget: unknown): string[] {
  return positiveAmount(budget) ? [budgetPrefix + budget.toLocaleString("zh-CN")] : [];
}

const pace = /^(?:节奏)?(?:标准|特种兵|慢游|轻松|休闲|悠闲|舒缓|慢节奏|紧凑|高强度)$/;
const replacedLabels: Record<TravelStyle, RegExp> = {
  标准: pace,
  特种兵: pace,
  慢游: pace,
  亲子: /^亲子游?$/,
  银发: /^银发游?$/,
  吃货: /^(?:美食|吃货)$/,
};

/** A pace replaces the previous pace. Interests and unrelated requests survive. */
export function revisionLabels(revisions: string[], choice?: TravelStyle) {
  const replaced = choice && replacedLabels[choice];
  return revisions.filter((label) => !label.startsWith(budgetPrefix) && !replaced?.test(label.trim()));
}
