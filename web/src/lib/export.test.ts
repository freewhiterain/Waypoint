import { describe, expect, it } from "vitest";
import type { TravelPlanDraft } from "@/api/types";
import { amapNavUrl, buildGpx, buildIcs, buildKml, buildRoadbookHtml } from "./export";

function samplePlan(): TravelPlanDraft {
  return {
    requirement: {
      destination: "成都 <script>alert(1)</script>",
      departure_date: "2026-08-01",
      days: 1,
      adults: 2,
      children: 0,
      styles: [],
      food_preferences: [],
      budget: 1000,
    },
    itinerary: [
      {
        day: 1,
        date: "2026-08-01",
        notes: ["天气：晴"],
        slots: [
          {
            period: "morning",
            title: "人民公园 & <茶馆>",
            description: "喝茶；\n看风景",
            location: "成都人民公园",
            travel_minutes: 20,
            travel_mode: "walk",
            opening_window: "09:00-18:00",
            estimated_cost: 25,
          },
        ],
      },
    ],
    worker_results: [
      {
        worker: "attractions",
        status: "completed",
        summary: "",
        options: [
          {
            id: "park",
            name: "人民公园 & <茶馆>",
            category: "公园",
            description: "",
            attributes: { latitude: 30.657, longitude: 104.065 },
          },
        ],
        evidence: [],
        warnings: [],
      },
    ],
    evidence: [],
    warnings: [],
    status: "draft",
  };
}

describe("travel exports", () => {
  it("escapes dynamic HTML content and includes an Amap navigation link", () => {
    const html = buildRoadbookHtml(samplePlan());

    expect(html).toContain("成都 &lt;script&gt;alert(1)&lt;/script&gt;");
    expect(html).toContain("人民公园 &amp; &lt;茶馆&gt;");
    expect(html).not.toContain("<script>alert(1)</script>");
    expect(html).toContain("@media print");
    expect(html).toContain("https://uri.amap.com/marker?position=104.065,30.657");
    expect(html).toContain("营业时间：09:00-18:00");
  });

  it("creates China-time calendar events with RFC 5545 escaping", () => {
    const ics = buildIcs(samplePlan());

    expect(ics).toContain("BEGIN:VCALENDAR\r\n");
    expect(ics).toContain("BEGIN:VEVENT\r\n");
    expect(ics).toContain("DTSTART;TZID=Asia/Shanghai:20260801T090000");
    expect(ics).toContain("DTEND;TZID=Asia/Shanghai:20260801T120000");
    expect(ics).toContain("SUMMARY:人民公园 & <茶馆>");
    expect(ics).toContain("LOCATION:成都人民公园");
    expect(ics).toContain("END:VEVENT\r\nEND:VCALENDAR");
  });

  it("outputs well-formed GPX 1.1 and KML 2.2 XML", () => {
    const parser = new DOMParser();
    const gpx = parser.parseFromString(buildGpx(samplePlan()), "application/xml");
    const kml = parser.parseFromString(buildKml(samplePlan()), "application/xml");

    expect(gpx.querySelector("parsererror")).toBeNull();
    expect(gpx.documentElement.getAttribute("version")).toBe("1.1");
    expect(gpx.getElementsByTagName("wpt")).toHaveLength(1);
    expect(kml.querySelector("parsererror")).toBeNull();
    expect(kml.documentElement.namespaceURI).toBe("http://www.opengis.net/kml/2.2");
    expect(kml.getElementsByTagName("Placemark")).toHaveLength(2);
  });

  it("formats coordinate and search navigation URLs", () => {
    expect(amapNavUrl("人民公园", "成都", { lat: 30.657, lng: 104.065 })).toBe(
      "https://uri.amap.com/marker?position=104.065,30.657&name=%E4%BA%BA%E6%B0%91%E5%85%AC%E5%9B%AD&callnative=0",
    );
    expect(amapNavUrl("人民公园", "成都")).toBe(
      "https://uri.amap.com/search?keyword=%E6%88%90%E9%83%BD%20%E4%BA%BA%E6%B0%91%E5%85%AC%E5%9B%AD",
    );
  });
});
