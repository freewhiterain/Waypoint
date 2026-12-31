import TrialPanel from "./TrialPanel";
import { useEffect, useMemo, useState } from "react";
import { Check, Loader2, Trash2, X } from "lucide-react";
import { api, type ApprovalRecord, type PreferenceRecord } from "@/api/client";
import { useChat } from "@/store/chat";

const FIELDS = [
  { key: "origin", label: "常驻出发地", hint: "例如：杭州", kind: "text" },
  { key: "food_preferences", label: "饮食忌口", hint: "用顿号或逗号分隔，例如：不吃辣、素食", kind: "list" },
  { key: "styles", label: "偏好节奏", hint: "用顿号或逗号分隔，例如：轻松、文化", kind: "list" },
  { key: "budget", label: "常用预算", hint: "每次旅行预算（元）", kind: "number" },
] as const;

function displayValue(value: unknown): string {
  return Array.isArray(value) ? value.join("、") : String(value ?? "");
}

function parseValue(key: string, raw: string): unknown {
  const field = FIELDS.find((item) => item.key === key)!;
  const value = raw.trim();
  if (field.kind === "list") return value.split(/[、,，]/).map((item) => item.trim()).filter(Boolean);
  if (field.kind === "number") {
    const amount = Number(value);
    if (!Number.isFinite(amount) || amount < 0) throw new Error("预算请输入大于等于 0 的数字");
    return amount;
  }
  if (!value) throw new Error("请先填写偏好内容");
  return value;
}

export function PreferencesModal({ onClose }: { onClose: () => void }) {
  const { notify } = useChat();
  const [records, setRecords] = useState<PreferenceRecord[]>([]);
  const [key, setKey] = useState<string>(FIELDS[0].key);
  const [value, setValue] = useState("");
  const [pending, setPending] = useState<{ approval: ApprovalRecord; label: string; value: unknown } | null>(null);
  const [loading, setLoading] = useState(false);

  const latest = useMemo(() => {
    const found = new Map<string, PreferenceRecord>();
    for (const record of [...records].sort((a, b) => b.updated_at.localeCompare(a.updated_at))) {
      if (!found.has(record.key)) found.set(record.key, record);
    }
    return [...found.values()];
  }, [records]);

  const refresh = async () => {
    const result = await api.listPreferences();
    setRecords(result.items);
  };

  useEffect(() => {
    refresh().catch((error) => notify((error as Error).message, true));
  }, []);

  const submitProposal = async () => {
    try {
      const nextValue = parseValue(key, value);
      setLoading(true);
      const approval = await api.proposePreference({ task_id: `preference-${Date.now()}`, key, value: nextValue });
      setPending({ approval, label: FIELDS.find((field) => field.key === key)!.label, value: nextValue });
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setLoading(false);
    }
  };

  const decide = async (decision: "approve" | "reject") => {
    if (!pending || loading) return;
    setLoading(true);
    try {
      await api.decideApproval(pending.approval.id, decision);
      if (decision === "approve") {
        await refresh();
        notify("长期偏好已更新");
      }
      setPending(null);
    } catch (error) {
      notify((error as Error).message, true);
    } finally {
      setLoading(false);
    }
  };

  const closeModal = async () => {
    if (loading) return;
    if (pending) await decide("reject");
    onClose();
  };

  const remove = async (record: PreferenceRecord) => {
    const label = FIELDS.find((field) => field.key === record.key)?.label || record.key;
    if (!window.confirm(`删除“${label}”偏好？`)) return;
    try {
      await api.deletePreference(record.key);
      await refresh();
      notify("偏好已删除");
    } catch (error) {
      notify((error as Error).message, true);
    }
  };

  return (
    <div className="fixed inset-0 z-[1300] flex items-center justify-center bg-ink-950/50 p-4" role="dialog" aria-modal="true" aria-labelledby="preferences-title">
      <section className="max-h-[88vh] w-full max-w-lg overflow-y-auto rounded-2xl bg-white p-5 shadow-float dark:bg-ink-900">
        <header className="flex items-start justify-between gap-3">
          <div>
            <h2 id="preferences-title" className="text-lg font-semibold">偏好设置</h2>
            <p className="mt-1 text-xs text-ink-400">只保存你明确确认的长期偏好。</p>
          </div>
          <button className="btn-ghost h-9 w-9 p-0" onClick={() => void closeModal()} disabled={loading} aria-label="关闭偏好设置"><X className="h-4 w-4" /></button>
        </header>
        <TrialPanel />

        <div className="mt-5">
          <h3 className="text-sm font-medium">已确认偏好</h3>
          {latest.length ? (
            <ul className="mt-2 space-y-2">
              {latest.map((record) => (
                <li key={record.key} className="flex items-center gap-2 rounded-xl bg-ink-50 px-3 py-2.5 dark:bg-ink-800">
                  <div className="min-w-0 flex-1">
                    <p className="text-xs text-ink-400">{FIELDS.find((field) => field.key === record.key)?.label || record.key}</p>
                    <p className="truncate text-sm">{displayValue(record.value)}</p>
                  </div>
                  <button
                    className="btn-ghost h-8 px-2 text-xs"
                    onClick={() => {
                      setKey(record.key);
                      setValue(displayValue(record.value));
                    }}
                  >更新</button>
                  <button className="btn-ghost h-8 w-8 p-0 text-ink-400 hover:text-red-600" onClick={() => void remove(record)} aria-label={`删除${record.key}偏好`}>
                    <Trash2 className="h-4 w-4" />
                  </button>
                </li>
              ))}
            </ul>
          ) : <p className="mt-2 rounded-xl bg-ink-50 px-3 py-3 text-sm text-ink-400 dark:bg-ink-800">还没有确认的长期偏好。</p>}
        </div>

        <div className="mt-5 border-t border-ink-100 pt-4 dark:border-ink-800">
          <h3 className="text-sm font-medium">添加或更新</h3>
          <div className="mt-2 flex gap-2">
            <select className="input w-36 shrink-0" value={key} onChange={(event) => setKey(event.target.value)}>
              {FIELDS.map((field) => <option key={field.key} value={field.key}>{field.label}</option>)}
            </select>
            <input className="input min-w-0 flex-1" value={value} onChange={(event) => setValue(event.target.value)} placeholder={FIELDS.find((field) => field.key === key)!.hint} />
          </div>
          <button className="btn-primary mt-3 w-full justify-center" onClick={() => void submitProposal()} disabled={loading || !value.trim()}>
            {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}
            提交偏好并确认
          </button>
        </div>

        {pending && (
          <div className="mt-4 rounded-xl border border-sun-300 bg-sun-50 p-4 dark:border-sun-500/30 dark:bg-sun-500/10" role="alertdialog" aria-label="确认长期偏好">
            <p className="text-sm font-medium">确认将以下内容保存为长期偏好？</p>
            <p className="mt-1 text-sm text-ink-600 dark:text-ink-200">{pending.label}：{displayValue(pending.value)}</p>
            <div className="mt-3 flex justify-end gap-2">
              <button className="btn-ghost h-9 px-3 text-sm" onClick={() => void decide("reject")} disabled={loading}>取消</button>
              <button className="btn-primary h-9 px-3 text-sm" onClick={() => void decide("approve")} disabled={loading}>
                {loading && <Loader2 className="h-4 w-4 animate-spin" />}确认保存
              </button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
