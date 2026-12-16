import { describe, expect, it } from "vitest";
import { detailFields, detailChanges, readTripContext, defaultStyle, revisionLabels, confirmedLabels, confirmedContext } from "./details";

describe("旅行条件确认", () => {
  const context = {
    arrival_time: "10:00", departure_time: "17:00", adults: 2, budget: 2000,
    styles: ["节奏轻松"], must_visit: ["西湖"],
  };

  it("识别上下文中的慢游倾向，默认值不回写成用户选择", () => {
    const baseline = readTripContext(context);
    expect(defaultStyle(baseline?.styles)).toBe("慢游");
    expect(detailChanges(baseline, detailFields(baseline), 2)).toEqual({});
    expect(detailChanges(undefined, detailFields(), 1)).toEqual({});
  });

  it("切换节奏只移除原来的节奏，选择主题保留节奏和其他主题", () => {
    const labels = ["节奏轻松", "美食", "亲子", "必去 西湖"];
    expect(revisionLabels(labels, "标准")).toEqual(["美食", "亲子", "必去 西湖"]);
    expect(revisionLabels(labels, "吃货")).toEqual(["节奏轻松", "亲子", "必去 西湖"]);
    expect(revisionLabels(labels, "银发")).toEqual(labels);
    expect(revisionLabels(["亲子游", "银发游", "亲子摄影"], "亲子")).toEqual(["银发游", "亲子摄影"]);
    expect(revisionLabels(["银发游", "轻松"], "银发")).toEqual(["轻松"]);
    expect(revisionLabels(labels)).toEqual(labels);
    expect(confirmedLabels(confirmedContext(undefined, { style: "吃货" }))).toEqual(["吃货"]);
    expect(confirmedLabels(confirmedContext(undefined, { style: "无效" }))).toEqual([]);
  });

  it("仅传输用户修改的字段，明确清空时间和预算", () => {
    const next = { ...detailFields(context), arrival_time: "", budget: "", children: "1", ignore: true };
    expect(detailChanges(context, next, 2)).toEqual({
      details: { arrival_time: null, children: 1, budget: null, use_preferences: false },
    });
  });

  it("临时预算保留两位小数，不把 0 名儿童误判成未填写", () => {
    const base = { children: 1 };
    const next = { ...detailFields(base), children: "0", budget: "1500.50" };
    expect(detailChanges(base, next, 3)).toEqual({ details: { children: 0, budget: 1500.5 } });
  });

  it("同日往返校验先后顺序，跨日行程可晚到早走", () => {
    const next = { ...detailFields(), arrival_time: "21:30", departure_time: "08:30" };
    expect(detailChanges(undefined, next, 1).error).toContain("离开");
    expect(detailChanges(undefined, next, 2).details).toEqual({ arrival_time: "21:30", departure_time: "08:30" });
  });

  it.each([
    ["adults", "0"], ["adults", "31"], ["adults", "1.5"], ["adults", ""],
    ["children", "21"], ["children", "-1"], ["arrival_time", "25:30"],
    ["budget", "-1"], ["budget", "0"], ["budget", "1.235"], ["budget", "1e4"],
  ])("阻止提交 %s=%s", (field, value) => {
    const next = { ...detailFields(), [field]: value };
    expect(detailChanges(undefined, next, 2).error).toBeTruthy();
  });

  it("历史字段错误时保留仍然有效的信息", () => {
    const current = readTripContext({ ...context, departure_time: "24:88", adults: null });
    expect(detailFields(current)).toMatchObject({ departure_time: "", arrival_time: "10:00", budget: "2000" });
    expect(readTripContext({})).toBeUndefined();
  });
});
