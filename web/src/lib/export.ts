import type { TimeSlot, TravelPlanDraft } from "@/api/types";
import { estimateCost } from "@/lib/cost";
import { dayRoutes, pointForTitle, pointIndex } from "@/lib/places";
import { PERIOD_LABELS, splitNotes } from "@/lib/format";

type Coordinates = { lat: number; lng: number };

const SLOT_TIMES: Record<TimeSlot["period"], [string, string]> = {
  morning: ["090000", "120000"],
  lunch: ["120000", "133000"],
  afternoon: ["140000", "163000"],
  late_afternoon: ["163000", "180000"],
  evening: ["180000", "200000"],
  night: ["200000", "213000"],
};

function escapeHtml(value: unknown): string {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function escapeXml(value: unknown): string {
  return escapeHtml(value);
}

function icsText(value: unknown): string {
  return String(value ?? "")
    .replace(/\\/g, "\\\\")
    .replace(/\r?\n/g, "\\n")
    .replace(/,/g, "\\,")
    .replace(/;/g, "\\;");
}

function foldIcsLine(line: string): string {
  const segments: string[] = [];
  let segment = "";
  let bytes = 0;
  for (const character of line) {
    const size = new TextEncoder().encode(character).length;
    if (bytes + size > 75) {
      segments.push(segment);
      segment = " ";
      bytes = 1;
    }
    segment += character;
    bytes += size;
  }
  segments.push(segment);
  return segments.join("\r\n");
}

function formatDateTime(date: string, time: string): string {
  return `${date.replace(/-/g, "")}T${time}`;
}

function slotDescription(slot: TimeSlot): string {
  return [
    slot.description,
    slot.travel_minutes == null ? "" : `交通时间：约 ${slot.travel_minutes} 分钟${slot.travel_mode === "walk" ? "（步行）" : ""}`,
    slot.opening_window ? `营业时间：${slot.opening_window}` : "",
    slot.estimated_cost == null ? "" : `预计费用：¥${Math.round(slot.estimated_cost)}`,
  ].filter(Boolean).join("\n");
}

function formatMoney(value: number): string {
  return `¥${Math.round(value).toLocaleString("zh-CN")}`;
}

/** Build an Amap marker URL when coordinates are known, otherwise search by city and place. */
export function amapNavUrl(name: string, city: string, point?: Coordinates): string {
  if (point) {
    return `https://uri.amap.com/marker?position=${point.lng},${point.lat}&name=${encodeURIComponent(name)}&callnative=0`;
  }
  return `https://uri.amap.com/search?keyword=${encodeURIComponent(`${city} ${name}`)}`;
}

/** A self-contained roadbook that can be saved locally or printed without loading remote assets. */
export function buildRoadbookHtml(plan: TravelPlanDraft): string {
  const requirement = plan.requirement;
  const estimate = estimateCost(plan);
  const hotelNote = splitNotes(plan.itinerary[0]?.notes || []).hotel;
  const hotelName = hotelNote?.split("。")[0] || "未提供住宿信息";
  const hotelOption = plan.worker_results.find((result) => result.worker === "hotel")?.options.find((option) => option.name === hotelName);
  const places = pointIndex(plan);
  const hotelPoint = pointForTitle(places, hotelName);
  const hotelSection = hotelNote
    ? `<section class="hotel"><h2>住宿</h2><p><strong>${escapeHtml(hotelName)}</strong></p><p>${escapeHtml(hotelNote.split("。").slice(1).join("。"))}</p>${hotelOption?.estimated_cost == null ? "" : `<p>参考房价：${formatMoney(hotelOption.estimated_cost)} / 晚</p>`}<a href="${escapeHtml(amapNavUrl(hotelName, requirement.destination, hotelPoint))}" target="_blank" rel="noopener noreferrer">高德导航</a></section>`
    : "";

  const days = plan.itinerary.map((day) => {
    const { weather, other } = splitNotes(day.notes);
    const slots = day.slots.map((slot, index) => {
      const point = pointForTitle(places, slot.title);
      const navigation = `<a class="nav" href="${escapeHtml(amapNavUrl(slot.title, requirement.destination, point))}" target="_blank" rel="noopener noreferrer">高德导航</a>`;
      const travel = slot.travel_minutes == null ? "" : `<p class="meta">${index === 0 ? "从住处出发" : slot.travel_mode === "walk" ? "步行" : "路上"}约 ${escapeHtml(slot.travel_minutes)} 分钟</p>`;
      const opening = slot.opening_window ? `<span>营业时间：${escapeHtml(slot.opening_window)}</span>` : "";
      const cost = slot.estimated_cost == null ? "" : `<span>参考费用：${formatMoney(slot.estimated_cost)}${slot.period === "lunch" || slot.period === "evening" ? " / 人" : ""}</span>`;
      return `<li><div class="slot-head"><span class="period">${escapeHtml(PERIOD_LABELS[slot.period])}</span><h3>${escapeHtml(slot.title)}</h3>${navigation}</div>${travel}<p>${escapeHtml(slot.description)}</p>${opening || cost ? `<div class="meta">${opening}${cost}</div>` : ""}</li>`;
    }).join("");
    return `<section class="day"><header><div><h2>第 ${escapeHtml(day.day)} 天</h2><p>${escapeHtml(day.date)}</p></div>${weather ? `<p class="weather">${escapeHtml(weather)}</p>` : ""}</header>${other.length ? `<p class="notes">${escapeHtml(other.join(" "))}</p>` : ""}<ol>${slots}</ol></section>`;
  }).join("");

  return `<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>${escapeHtml(requirement.destination)} 行程路书</title>
<style>
:root{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;color:#172033;background:#f5f6f8}*{box-sizing:border-box}body{margin:0;padding:32px}.book{max-width:900px;margin:auto}.hero,.card{background:#fff;border:1px solid #e3e7ed;border-radius:18px;padding:24px;margin-bottom:18px}.hero{background:linear-gradient(135deg,#fff7ed,#fff);border-color:#fed7aa}h1{margin:0 0 8px;font-size:30px}.subtitle,.muted,.meta{color:#64748b}.subtitle{margin:0}.budget-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-top:18px}.budget-grid div{background:#f8fafc;border-radius:12px;padding:12px}.budget-grid small{display:block;color:#64748b;margin-bottom:4px}.hotel h2,.day h2{margin:0;font-size:20px}.hotel p{margin:8px 0}.hotel a,.nav{color:#c2410c;font-weight:600}.day>header{display:flex;justify-content:space-between;gap:12px;align-items:center;border-bottom:1px solid #e8ebf0;padding-bottom:12px}.day>header p{margin:4px 0 0;color:#64748b}.weather{max-width:55%;text-align:right}.day ol{list-style:none;margin:16px 0 0;padding:0}.day li{padding:14px 0;border-bottom:1px solid #edf0f3}.day li:last-child{border-bottom:0}.slot-head{display:flex;align-items:center;gap:10px}.slot-head h3{font-size:16px;margin:0;flex:1}.period{white-space:nowrap;background:#fff7ed;color:#9a3412;border-radius:8px;padding:4px 8px;font-size:12px}.day li p{line-height:1.65;margin:8px 0}.day li .meta{display:flex;gap:16px;flex-wrap:wrap;font-size:13px}.notes{color:#64748b;margin:12px 0 0}@media(max-width:640px){body{padding:14px}.hero,.card{padding:18px}.budget-grid{grid-template-columns:repeat(2,1fr)}.slot-head{flex-wrap:wrap}.slot-head h3{flex-basis:calc(100% - 84px)}.weather{font-size:13px}}@media print{body{padding:0;background:#fff;color:#111}.book{max-width:none}.hero,.card{break-inside:avoid;border-color:#bbb;box-shadow:none;margin-bottom:12px;padding:16px}.day{break-inside:avoid}a{color:inherit;text-decoration:none}.nav{font-size:12px}.budget-grid div{border:1px solid #ddd}}
</style></head><body><main class="book"><header class="hero"><h1>${escapeHtml(requirement.destination)} · ${escapeHtml(requirement.days)} 天游程</h1><p class="subtitle">${escapeHtml(requirement.departure_date)} 出发${requirement.origin ? ` · 从 ${escapeHtml(requirement.origin)} 出发` : ""} · ${escapeHtml(requirement.adults)} 位成人${requirement.children ? `、${escapeHtml(requirement.children)} 位儿童` : ""}</p><div class="budget-grid"><div><small>门票</small><strong>${formatMoney(estimate.tickets)}</strong></div><div><small>餐饮</small><strong>${formatMoney(estimate.meals)}</strong></div><div><small>住宿 · ${estimate.nights} 晚</small><strong>${formatMoney(estimate.hotel)}</strong></div><div><small>总计${requirement.budget ? ` / 预算 ${formatMoney(requirement.budget)}` : ""}</small><strong>${formatMoney(estimate.total)}</strong></div></div><p class="meta">按 ${escapeHtml(estimate.people)} 人估算；未计城际交通和市内打车。${estimate.unknown ? `另有 ${escapeHtml(estimate.unknown)} 处价格待确认。` : ""} 价格仅供参考。</p></header>${hotelSection}${days}<footer class="muted">行程信息由 WayPoint 生成，营业时间和价格请以现场为准。</footer></main></body></html>`;
}

/** Create RFC 5545 calendar data using the itinerary's China local time slots. */
export function buildIcs(plan: TravelPlanDraft): string {
  const stamp = `${plan.requirement.departure_date.replace(/-/g, "")}T000000Z`;
  const lines = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//WayPoint//Trip Roadbook//ZH",
    "CALSCALE:GREGORIAN",
    "METHOD:PUBLISH",
    "BEGIN:VTIMEZONE",
    "TZID:Asia/Shanghai",
    "BEGIN:STANDARD",
    "DTSTART:19700101T000000",
    "TZOFFSETFROM:+0800",
    "TZOFFSETTO:+0800",
    "TZNAME:CST",
    "END:STANDARD",
    "END:VTIMEZONE",
  ];
  let eventIndex = 0;
  for (const day of plan.itinerary) {
    for (const slot of day.slots) {
      const [start, end] = SLOT_TIMES[slot.period];
      const description = slotDescription(slot);
      lines.push(
        "BEGIN:VEVENT",
        `UID:waypoint-${day.day}-${eventIndex++}@waypoint.local`,
        `DTSTAMP:${stamp}`,
        `DTSTART;TZID=Asia/Shanghai:${formatDateTime(day.date, start)}`,
        `DTEND;TZID=Asia/Shanghai:${formatDateTime(day.date, end)}`,
        `SUMMARY:${icsText(slot.title)}`,
        `LOCATION:${icsText(slot.location || slot.title)}`,
        `DESCRIPTION:${icsText(description)}`,
        "END:VEVENT",
      );
    }
  }
  lines.push("END:VCALENDAR");
  return lines.map(foldIcsLine).join("\r\n") + "\r\n";
}

function planPoints(plan: TravelPlanDraft): { routes: ReturnType<typeof dayRoutes>; waypoints: Map<string, ReturnType<typeof dayRoutes>[number]["points"][number]> } {
  const routes = dayRoutes(plan);
  const waypoints = new Map<string, ReturnType<typeof dayRoutes>[number]["points"][number]>();
  for (const route of routes) {
    for (const point of route.points) {
      waypoints.set(`${point.name}\u0000${point.lat}\u0000${point.lng}`, point);
    }
  }
  return { routes, waypoints };
}

/** Build a GPX 1.1 document with deduplicated waypoints and one track per itinerary day. */
export function buildGpx(plan: TravelPlanDraft): string {
  const { routes, waypoints } = planPoints(plan);
  const waypointXml = [...waypoints.values()].map((point) =>
    `<wpt lat="${point.lat}" lon="${point.lng}"><name>${escapeXml(point.name)}</name></wpt>`,
  ).join("");
  const tracks = routes.filter((route) => route.points.length > 0).map((route) =>
    `<trk><name>${escapeXml(`第 ${route.day} 天`)}</name><trkseg>${route.points.map((point) =>
      `<trkpt lat="${point.lat}" lon="${point.lng}"><name>${escapeXml(point.name)}</name></trkpt>`,
    ).join("")}</trkseg></trk>`,
  ).join("");
  return `<?xml version="1.0" encoding="UTF-8"?><gpx version="1.1" creator="WayPoint" xmlns="http://www.topografix.com/GPX/1/1"><metadata><name>${escapeXml(`${plan.requirement.destination} 行程`)}</name></metadata>${waypointXml}${tracks}</gpx>`;
}

/** Build a KML 2.2 document with point placemarks and a LineString for each itinerary day. */
export function buildKml(plan: TravelPlanDraft): string {
  const { routes, waypoints } = planPoints(plan);
  const waypointXml = [...waypoints.values()].map((point) =>
    `<Placemark><name>${escapeXml(point.name)}</name><Point><coordinates>${point.lng},${point.lat},0</coordinates></Point></Placemark>`,
  ).join("");
  const tracks = routes.filter((route) => route.points.length > 0).map((route) =>
    `<Placemark><name>${escapeXml(`第 ${route.day} 天路线`)}</name><LineString><tessellate>1</tessellate><coordinates>${route.points.map((point) => `${point.lng},${point.lat},0`).join(" ")}</coordinates></LineString></Placemark>`,
  ).join("");
  return `<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>${escapeXml(`${plan.requirement.destination} 行程`)}</name>${waypointXml}${tracks}</Document></kml>`;
}

export function downloadTextFile(filename: string, content: string, mimeType: string): void {
  const blobUrl = URL.createObjectURL(new Blob([content], { type: mimeType }));
  const anchor = document.createElement("a");
  anchor.href = blobUrl;
  anchor.download = filename;
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(blobUrl), 1000);
}

export function printRoadbook(plan: TravelPlanDraft): void {
  const html = buildRoadbookHtml(plan);
  const popup = window.open("", "_blank");
  if (popup) {
    popup.document.open();
    popup.document.write(html);
    popup.document.close();
    window.setTimeout(() => {
      popup.focus();
      popup.print();
    }, 300);
    return;
  }

  const frame = document.createElement("iframe");
  frame.title = "打印行程路书";
  frame.style.position = "fixed";
  frame.style.width = "0";
  frame.style.height = "0";
  frame.style.border = "0";
  frame.srcdoc = html;
  frame.onload = () => {
    frame.contentWindow?.focus();
    frame.contentWindow?.print();
    window.setTimeout(() => frame.remove(), 1000);
  };
  document.body.appendChild(frame);
}
