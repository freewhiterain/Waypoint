export interface ExpenseItem {
  id: string;
  title: string;
  category: string;
  amountYuan: number;
  payer: string;
  splitAmong: string[];
  createdAt: string;
}

export interface PersonBalance {
  name: string;
  paid: number;
  owed: number;
  net: number;
}

export interface SettlementTransfer {
  from: string;
  to: string;
  amount: number;
}

export interface SettlementSummary {
  total: number;
  people: PersonBalance[];
  transfers: SettlementTransfer[];
}

export interface ExpenseState {
  participants: string[];
  items: ExpenseItem[];
}

export function expenseStorageKey(plan: TravelPlanDraft): string {
  const { destination, departure_date, days } = plan.requirement;
  return `waypoint.expenses:${encodeURIComponent(destination)}:${departure_date}:${days}`;
}

export function loadExpenseState(plan: TravelPlanDraft): ExpenseState | null {
  try {
    const parsed = JSON.parse(localStorage.getItem(expenseStorageKey(plan)) || "null");
    if (!parsed || !Array.isArray(parsed.participants) || !Array.isArray(parsed.items)) return null;
    return {
      participants: parsed.participants.filter((name: unknown) => typeof name === "string"),
      items: parsed.items.filter((item: unknown): item is ExpenseItem => !!item && typeof item === "object" && "id" in item && "amountYuan" in item),
    };
  } catch {
    return null;
  }
}

export function saveExpenseState(plan: TravelPlanDraft, state: ExpenseState): void {
  try {
    localStorage.setItem(expenseStorageKey(plan), JSON.stringify(state));
  } catch {
    /* 浏览器存储不可用时，账单仍可在当前界面使用 */
  }
}

const yuan = (cents: number) => Number((cents / 100).toFixed(2));

function toCents(amount: number): number {
  const [mantissa, exponentText] = amount.toString().toLowerCase().split("e");
  const exponent = Number(exponentText || 0);
  const [whole, fraction = ""] = mantissa.split(".");
  const digits = BigInt(`${whole}${fraction}` || "0");
  const scale = fraction.length - exponent;
  let cents: bigint;
  if (scale <= 2) cents = digits * 10n ** BigInt(2 - scale);
  else {
    const divisor = 10n ** BigInt(scale - 2);
    cents = (digits + divisor / 2n) / divisor;
  }
  if (cents > BigInt(Number.MAX_SAFE_INTEGER)) throw new Error("费用金额超出安全范围");
  return Number(cents);
}

export function settleExpenses(participants: string[], items: ExpenseItem[]): SettlementSummary {
  const names = [...new Set(participants.map((name) => name.trim()).filter(Boolean))];
  const balances = new Map(names.map((name) => [name, { paid: 0, owed: 0 }]));
  let totalCents = 0;

  for (const item of items) {
    const amount = Number(item.amountYuan);
    if (!Number.isFinite(amount) || amount < 0) throw new Error("费用金额必须是非负数");
    const cents = toCents(amount);
    const payer = balances.get(item.payer);
    const split = [...new Set(item.splitAmong)].filter((name) => balances.has(name));
    if (!payer) throw new Error(`付款人不在同行人名单中：${item.payer}`);
    if (!split.length || split.length !== new Set(item.splitAmong).size) throw new Error("分摊对象必须是同行人名单中的成员");
    if (!Number.isSafeInteger(totalCents + cents) || !Number.isSafeInteger(payer.paid + cents)) {
      throw new Error("费用总额超出安全范围");
    }

    payer.paid += cents;
    totalCents += cents;
    const share = Math.floor(cents / split.length);
    let remainder = cents - share * split.length;
    for (const name of split) {
      balances.get(name)!.owed += share + (remainder-- > 0 ? 1 : 0);
    }
  }

  const people = names.map((name) => {
    const value = balances.get(name)!;
    return { name, paid: yuan(value.paid), owed: yuan(value.owed), net: yuan(value.paid - value.owed) };
  });
  const creditors = people.map((person) => ({ name: person.name, cents: Math.round(person.net * 100) })).filter((p) => p.cents > 0);
  const debtors = people.map((person) => ({ name: person.name, cents: -Math.round(person.net * 100) })).filter((p) => p.cents > 0);
  const transfers: SettlementTransfer[] = [];
  let debtor = 0;
  let creditor = 0;
  while (debtor < debtors.length && creditor < creditors.length) {
    const cents = Math.min(debtors[debtor].cents, creditors[creditor].cents);
    transfers.push({ from: debtors[debtor].name, to: creditors[creditor].name, amount: yuan(cents) });
    debtors[debtor].cents -= cents;
    creditors[creditor].cents -= cents;
    if (!debtors[debtor].cents) debtor += 1;
    if (!creditors[creditor].cents) creditor += 1;
  }
  return { total: yuan(totalCents), people, transfers };
}

export function formatSettlementText(planTitle: string, summary: SettlementSummary): string {
  const lines = [`【${planTitle}】同行费用结算`, `总支出：¥${summary.total.toFixed(2)}`];
  if (!summary.transfers.length) lines.push("目前无需转账，费用已结清。");
  else {
    lines.push("转账建议：");
    lines.push(...summary.transfers.map(({ from, to, amount }) => `${from} → ${to}：¥${amount.toFixed(2)}`));
  }
  return lines.join("\n");
}
import type { TravelPlanDraft } from "@/api/types";

