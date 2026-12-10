import type { TravelPlanDraft } from "@/api/types";

export const PACKING_CATEGORIES = ["证件与必备", "衣物与天气应对", "出行与电子", "同行专属"] as const;
export type PackingCategory = (typeof PACKING_CATEGORIES)[number];

export interface BookingReminder {
  place: string;
  tip: string;
}

export type PackingList = Record<PackingCategory, string[]> & { reminders: BookingReminder[] };

export interface PackingState {
  checkedItems: string[];
  customItems: string[];
}

const RESERVATION_LANDMARKS = [
  "故宫", "国家博物馆", "三星堆", "陕西历史博物馆", "兵马俑", "大熊猫", "迪士尼", "环球影城",
  "拙政园", "苏州博物馆", "湖北省博物馆", "布达拉宫", "莫高窟", "九寨沟",
];

export function generatePackingList(plan: TravelPlanDraft): PackingList {
  const items: Record<PackingCategory, string[]> = {
    "证件与必备": ["身份证", "手机", "钱包/银行卡", "门票与住宿预订凭证"],
    "衣物与天气应对": [`按 ${plan.requirement.days} 天准备换洗衣物`],
    "出行与电子": ["手机充电器", "充电宝", "耳机"],
    "同行专属": [],
  };
  const add = (category: PackingCategory, ...values: string[]) => {
    for (const value of values) if (!items[category].includes(value)) items[category].push(value);
  };

  const notes = plan.itinerary.flatMap((day) => day.notes || []).join(" ");
  if (/(雨|降水|降雨|rain|precipitation)/i.test(notes)) add("衣物与天气应对", "雨具（雨伞或雨衣）", "防水鞋");
  if (/(雪|降雪|snow)/i.test(notes)) add("衣物与天气应对", "防滑鞋", "手套", "围巾");
  if ([...notes.matchAll(/(-?\d+(?:\.\d+)?)\s*(?:°\s*C|℃|度)/gi)].some((match) => Number(match[1]) < 5)) {
    add("衣物与天气应对", "羽绒服", "保暖层");
  }
  if ([...notes.matchAll(/(-?\d+(?:\.\d+)?)\s*(?:°\s*C|℃|度)/gi)].some((match) => Number(match[1]) >= 28)) {
    add("衣物与天气应对", "防晒霜", "遮阳帽", "墨镜");
  }

  if (plan.requirement.children > 0) add("同行专属", "儿童水壶", "湿巾", "儿童常用药");
  if (plan.requirement.styles.some((style) => /(轻松|休闲|舒适|老人|长辈|老年|慢节奏)/.test(style))) {
    add("同行专属", "舒适步行鞋", "常备药");
  }

  const reminders = RESERVATION_LANDMARKS
    .filter((place) => plan.itinerary.some((day) => day.slots.some((slot) => `${slot.title} ${slot.description}`.includes(place))))
    .map((place) => ({
      place,
      tip: `尽早通过${place}官方渠道核对开放日期、实名要求和预约时段，预约成功后保存订单与入场证件。`,
    }));
  return { ...items, reminders };
}

export function packingStorageKey(plan: TravelPlanDraft): string {
  const { destination, departure_date, days } = plan.requirement;
  return `waypoint.packing:${encodeURIComponent(destination)}:${departure_date}:${days}`;
}

export function loadPackingState(plan: TravelPlanDraft): PackingState {
  try {
    const parsed = JSON.parse(localStorage.getItem(packingStorageKey(plan)) || "null");
    return {
      checkedItems: Array.isArray(parsed?.checkedItems) ? parsed.checkedItems.filter((item: unknown) => typeof item === "string") : [],
      customItems: Array.isArray(parsed?.customItems) ? parsed.customItems.filter((item: unknown) => typeof item === "string") : [],
    };
  } catch {
    return { checkedItems: [], customItems: [] };
  }
}

export function savePackingState(plan: TravelPlanDraft, state: PackingState): void {
  try {
    localStorage.setItem(packingStorageKey(plan), JSON.stringify({
      checkedItems: [...new Set(state.checkedItems)],
      customItems: [...new Set(state.customItems.map((item) => item.trim()).filter(Boolean))],
    }));
  } catch {
    /* 浏览器存储不可用时，清单仍可在当前界面使用 */
  }
}
