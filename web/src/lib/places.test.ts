import { describe, expect, it } from "vitest";
import { dayRoutes, deoverlapMarkers, hasPlaces, hotelName, missingStops } from "./places";
import { day, plan, slot } from "@/test/fixtures";
import type { WorkerResult } from "@/api/types";

function located(worker: WorkerResult["worker"], name: string, lat: number, lng: number): WorkerResult {
  return {
    worker,
    status: "completed",
    summary: "",
    options: [{ id: name, name, category: worker, description: "", attributes: { latitude: lat, longitude: lng } }],
    evidence: [],
    warnings: [],
  };
}

describe("hasPlaces", () => {
  it("is false when every slot is free time", () => {
    expect(hasPlaces(plan([day(1, [slot("morning", "自由活动"), slot("afternoon", "春熙路分区自由活动")])]))).toBe(false);
    expect(hasPlaces(plan([]))).toBe(false);
  });
  it("is true with at least one concrete place", () => {
    expect(hasPlaces(plan([day(1, [slot("morning", "自由活动"), slot("afternoon", "武侯祠")])]))).toBe(true);
  });
});

describe("hotelName / dayRoutes", () => {
  it("reads the hotel name and starts each day's route there", () => {
    const p = plan(
      [day(1, [slot("morning", "武侯祠"), slot("afternoon", "没坐标")], ["住宿：桔子酒店。近地铁"]), day(2, [slot("morning", "锦里")])],
      { worker_results: [located("hotel", "桔子酒店", 30, 104), located("attractions", "武侯祠", 30.6, 104.0), located("attractions", "锦里", 30.6, 104.1)] },
    );
    expect(hotelName(p.itinerary[0])).toBe("桔子酒店");
    const routes = dayRoutes(p);
    expect(routes.map((r) => r.points.map((pt) => pt.name))).toEqual([
      ["桔子酒店", "武侯祠"],
      ["桔子酒店", "锦里"],
    ]);
    expect(hotelName(undefined)).toBeUndefined();
  });
});

describe("deoverlapMarkers", () => {
  it("moves nearby markers by a stable small offset and leaves distant markers alone", () => {
    const markers = [
      { name: "hotel", lat: 30, lng: 104, category: "hotel" },
      { name: "stop", lat: 30, lng: 104, category: "attractions" },
      { name: "nearby", lat: 30.0001, lng: 104, category: "attractions" },
      { name: "distant", lat: 30.01, lng: 104, category: "attractions" },
    ];

    const placed = deoverlapMarkers(markers);

    expect(placed[0]).toEqual(markers[0]);
    expect(Math.hypot(placed[1].lat - markers[1].lat, placed[1].lng - markers[1].lng)).toBeCloseTo(0.00045, 5);
    expect(placed[2]).not.toEqual(markers[2]);
    expect(placed[1]).not.toEqual(placed[2]);
    expect(placed[3]).toEqual(markers[3]);
    expect(deoverlapMarkers(markers)).toEqual(placed);
  });
});


describe("normalized place lookup", () => {
  it("matches spacing, bracket, branch suffix, and stem variations", () => {
    const p = plan(
      [day(1, [slot("morning", "大雁塔 （北广场店）"), slot("afternoon", "成都大熊猫繁育")])],
      { worker_results: [
        located("attractions", "大雁塔(北广场店)", 34.22, 108.96),
        located("attractions", "成都大熊猫繁育研究基地", 30.74, 104.14),
      ] },
    );

    expect(dayRoutes(p)[0].points.map((point) => point.lat)).toEqual([34.22, 30.74]);
  });

  it("reports distinct non-free stops without coordinates", () => {
    const p = plan([
      day(1, [slot("morning", "自由活动"), slot("afternoon", "无坐标景点")]),
      day(2, [slot("morning", "无 坐标景点"), slot("afternoon", "另一处")]),
    ]);

    expect(missingStops(p)).toEqual(["无坐标景点", "另一处"]);
  });
});
