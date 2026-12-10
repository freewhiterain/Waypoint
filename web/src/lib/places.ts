import type { ItineraryDay, TravelPlanDraft } from "@/api/types";
import { splitNotes } from "./format";

export interface Point {
  name: string;
  lat: number;
  lng: number;
  category: string;
}

export const DAY_COLORS = ["#fb6110", "#2563eb", "#14a37c", "#9333ea", "#e11d48", "#0891b2", "#ca8a04"];

function isFreeActivity(title: string): boolean {
  return title.startsWith("自由") || title.endsWith("分区自由活动");
}

/** Remove spacing and store branch suffixes so titles from different sources still line up. */
function normalizePlaceName(name: string): string {
  return name
    .replace(/\s/g, "")
    .replace(/[（]/g, "(")
    .replace(/[）]/g, ")")
    .replace(/(?:\([^()]*店\))+$/g, "")
    .replace(/[()]/g, "")
    .toLocaleLowerCase();
}

/** At least one concrete place; plans made entirely of free-time slots stay text-only. */
export function hasPlaces(plan: TravelPlanDraft): boolean {
  return plan.itinerary.some((day) => day.slots.some((slot) => !isFreeActivity(slot.title)));
}

/** 行程里的地点名 → 候选上的坐标（地点库城市才有）。 */
export function pointIndex(plan: TravelPlanDraft): Map<string, Point> {
  const index = new Map<string, Point>();
  for (const result of plan.worker_results || []) {
    for (const option of result.options || []) {
      const lat = option.attributes?.latitude;
      const lng = option.attributes?.longitude;
      if (typeof lat === "number" && typeof lng === "number" && !index.has(option.name)) {
        index.set(option.name, { name: option.name, lat, lng, category: result.worker });
      }
    }
  }
  return index;
}

export function pointForTitle(index: Map<string, Point>, title: string): Point | undefined {
  const target = normalizePlaceName(title);
  for (const [name, point] of index) {
    if (normalizePlaceName(name) === target) return point;
  }
  if (target.length < 3) return undefined;
  for (const [name, point] of index) {
    const candidate = normalizePlaceName(name);
    if (candidate.length >= 3 && (candidate.includes(target) || target.includes(candidate))) return point;
  }
  return undefined;
}

export function missingStops(plan: TravelPlanDraft): string[] {
  const index = pointIndex(plan);
  const missing = new Map<string, string>();
  for (const day of plan.itinerary) {
    for (const slot of day.slots) {
      if (isFreeActivity(slot.title) || pointForTitle(index, slot.title)) continue;
      const key = normalizePlaceName(slot.title);
      if (!missing.has(key)) missing.set(key, slot.title);
    }
  }
  return [...missing.values()];
}

export function hotelName(day: ItineraryDay | undefined): string | undefined {
  const hotel = splitNotes(day?.notes || []).hotel;
  return hotel?.split("。")[0];
}

/** 每天的路线：住处 → 上午 → 下午 → 晚上，只保留有坐标的点。 */
export function dayRoutes(plan: TravelPlanDraft): { day: number; points: Point[]; hotel?: Point }[] {
  const index = pointIndex(plan);
  const hotel = pointForTitle(index, hotelName(plan.itinerary[0]) || "");
  return plan.itinerary.map((day) => {
    const stops = day.slots.map((slot) => pointForTitle(index, slot.title)).filter((p): p is Point => !!p);
    return { day: day.day, points: hotel ? [hotel, ...stops] : stops, hotel };
  });
}
