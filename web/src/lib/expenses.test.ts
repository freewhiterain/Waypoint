import { describe, expect, it } from "vitest";
import { formatSettlementText, settleExpenses, type ExpenseItem } from "./expenses";

function expense(overrides: Partial<ExpenseItem> = {}): ExpenseItem {
  return {
    id: "e1", title: "晚餐", category: "餐饮", amountYuan: 90, payer: "小林",
    splitAmong: ["小林", "阿明", "小周"], createdAt: "2026-12-11T12:00:00Z", ...overrides,
  };
}

describe("AA expense settlement", () => {
  it("splits expenses equally and minimizes transfers", () => {
    const result = settleExpenses(["小林", "阿明", "小周"], [expense()]);

    expect(result.people).toEqual([
      { name: "小林", paid: 90, owed: 30, net: 60 },
      { name: "阿明", paid: 0, owed: 30, net: -30 },
      { name: "小周", paid: 0, owed: 30, net: -30 },
    ]);
    expect(result.transfers).toEqual([
      { from: "阿明", to: "小林", amount: 30 },
      { from: "小周", to: "小林", amount: 30 },
    ]);
  });

  it("charges only the selected subset", () => {
    const result = settleExpenses(["小林", "阿明", "小周"], [expense({ amountYuan: 60, splitAmong: ["小林", "阿明"] })]);

    expect(result.people.map(({ owed }) => owed)).toEqual([30, 30, 0]);
    expect(result.transfers).toEqual([{ from: "阿明", to: "小林", amount: 30 }]);
  });

  it("nets multiple payers into a small transfer list", () => {
    const result = settleExpenses(["小林", "阿明", "小周"], [
      expense({ amountYuan: 60, splitAmong: ["小林", "阿明", "小周"] }),
      expense({ id: "e2", amountYuan: 30, payer: "阿明", splitAmong: ["小林", "阿明", "小周"] }),
    ]);

    expect(result.transfers).toEqual([{ from: "小周", to: "小林", amount: 30 }]);
  });

  it("conserves odd cents exactly and formats a copyable group summary", () => {
    const result = settleExpenses(["甲", "乙", "丙"], [expense({ amountYuan: 10, payer: "甲", splitAmong: ["甲", "乙", "丙"] })]);
    const transferred = result.transfers.reduce((sum, transfer) => sum + Math.round(transfer.amount * 100), 0);

    expect(result.people.reduce((sum, person) => sum + Math.round(person.owed * 100), 0)).toBe(1000);
    expect(transferred).toBe(666);
    expect(result.transfers.reduce((sum, transfer) => sum + transfer.amount, 0)).toBe(6.66);
    expect(formatSettlementText("北京三日游", result)).toContain("乙 → 甲：¥3.33");
  });

  it("rounds decimal yuan values to cents before splitting", () => {
    const result = settleExpenses(["甲", "乙"], [expense({ amountYuan: 1.005, payer: "甲", splitAmong: ["甲", "乙"] })]);

    expect(result.total).toBe(1.01);
    expect(result.people.reduce((sum, person) => sum + Math.round(person.owed * 100), 0)).toBe(101);
  });
});
