import { beforeEach, describe, expect, it } from "vitest";
import type { TravelPlanDraft } from "@/api/types";
import { generatePackingList, loadPackingState, packingStorageKey, savePackingState } from "./packing";

function plan(overrides: Partial<TravelPlanDraft> = {}): TravelPlanDraft {
  return {
    requirement: {
      destination: "北京", departure_date: "2026-12-20", days: 3, adults: 2, children: 1,
      styles: ["轻松游"], food_preferences: [],
    },
    itinerary: [
      { day: 1, date: "2026-12-20", notes: ["天气：小雨，最低气温 -2℃，最高气温 30℃，可能降雪"], slots: [{ period: "morning", title: "故宫博物院", description: "预约入场" }] },
    ],
    worker_results: [], evidence: [], warnings: [], status: "draft", ...overrides,
  };
}

describe("smart packing list", () => {
  beforeEach(() => localStorage.clear());

  it("adds weather, child and relaxed-pace essentials and a booking reminder", () => {
    const list = generatePackingList(plan());

    expect(list["衣物与天气应对"]).toEqual(expect.arrayContaining([
      "雨具（雨伞或雨衣）", "防水鞋", "羽绒服", "保暖层", "防滑鞋", "手套", "围巾", "防晒霜", "遮阳帽", "墨镜",
    ]));
    expect(list["同行专属"]).toEqual(expect.arrayContaining(["儿童水壶", "湿巾", "儿童常用药", "舒适步行鞋", "常备药"]));
    expect(list.reminders).toEqual([{ place: "故宫", tip: expect.stringContaining("官方渠道") }]);
  });

  it("persists checklist state and custom items under a trip-specific key", () => {
    const trip = plan();
    const state = { checkedItems: ["证件与必备:身份证"], customItems: ["相机", "  "] };
    savePackingState(trip, state);

    expect(packingStorageKey(trip)).toContain(encodeURIComponent("北京"));
    expect(loadPackingState(trip)).toEqual({ checkedItems: state.checkedItems, customItems: ["相机"] });
    expect(loadPackingState(plan({ requirement: { ...trip.requirement, days: 4 } }))).toEqual({ checkedItems: [], customItems: [] });
  });
});
