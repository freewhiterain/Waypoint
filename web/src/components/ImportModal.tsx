import { useState } from "react";
import { Loader2, Plus, Sparkles, X } from "lucide-react";
import { api, type BookingImportResult, type GuideImportResult, type MultiCityRequest } from "@/api/client";
import { useChat } from "@/store/chat";

type Tab = "guide" | "booking" | "multi";
const TAB_ITEMS: { id: Tab; label: string }[] = [
  { id: "guide", label: "攻略导入" },
  { id: "booking", label: "订单导入" },
  { id: "multi", label: "多城联程" },
];

function today(): string {
  const date = new Date();
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 10);
}

function Preview({ label, value }: { label: string; value: string }) {
  return <div className="rounded-lg bg-ink-50 px-3 py-2 dark:bg-ink-800"><dt className="text-[11px] text-ink-400">{label}</dt><dd className="mt-0.5 text-sm">{value}</dd></div>;
}

export function ImportModal({ onClose }: { onClose: () => void }) {
  const { send, openPlan, notify, busy, currentId } = useChat();
  const [tab, setTab] = useState<Tab>("guide");
  const [guideText, setGuideText] = useState("");
  const [guideDestination, setGuideDestination] = useState("");
  const [guideResult, setGuideResult] = useState<GuideImportResult | null>(null);
  const [bookingText, setBookingText] = useState("");
  const [bookingResult, setBookingResult] = useState<BookingImportResult | null>(null);
  const [departureDate, setDepartureDate] = useState(today);
  const [legs, setLegs] = useState([{ destination: "", days: "2" }, { destination: "", days: "2" }]);
  const [loading, setLoading] = useState(false);

  const importGuide = async () => {
    if (!guideText.trim()) return;
    setLoading(true);
    try {
      setGuideResult(await api.importGuide(guideText, guideDestination.trim() || undefined));
    } catch (error) {
      notify((error as Error).message || "攻略解析失败", true);
    } finally {
      setLoading(false);
    }
  };

  const importBooking = async () => {
    if (!bookingText.trim()) return;
    setLoading(true);
    try {
      setBookingResult(await api.importBooking(bookingText));
    } catch (error) {
      notify((error as Error).message || "订单解析失败", true);
    } finally {
      setLoading(false);
    }
  };

  const planMultiCity = async () => {
    const normalized = legs.map((leg) => ({ destination: leg.destination.trim(), days: Number(leg.days) }));
    if (normalized.some((leg) => !leg.destination || !Number.isInteger(leg.days) || leg.days < 1)) {
      notify("请填写每座城市和有效天数", true);
      return;
    }
    const base_requirement: MultiCityRequest["base_requirement"] = {
      destination: normalized[0].destination,
      departure_date: departureDate,
      days: normalized.reduce((total, leg) => total + leg.days, 0),
      origin: null,
      adults: 1,
      children: 0,
      styles: [],
      food_preferences: [],
    };
    setLoading(true);
    try {
      const result = await api.planMultiCity({
        legs: normalized,
        departure_date: departureDate,
        base_requirement,
        conversation_id: currentId || undefined,
      });
      openPlan(result.draft);
      notify("多城行程已生成");
      onClose();
    } catch (error) {
      notify((error as Error).message || "多城规划失败", true);
    } finally {
      setLoading(false);
    }
  };

  const sendPrompt = (prompt: string) => {
    if (busy) return;
    send(prompt);
    onClose();
  };

  return (
    <div className="fixed inset-0 z-[1300] flex items-center justify-center bg-ink-950/50 p-3 sm:p-5" role="dialog" aria-modal="true" aria-labelledby="import-title">
      <section className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-white p-4 shadow-float sm:p-6 dark:bg-ink-900">
        <header className="flex items-start justify-between gap-3">
          <div>
            <h2 id="import-title" className="text-lg font-semibold">导入旅行资料</h2>
            <p className="mt-1 text-xs text-ink-400">粘贴攻略或订单，提取可用信息后继续规划。</p>
          </div>
          <button className="btn-ghost h-9 w-9 p-0" onClick={onClose} aria-label="关闭导入窗口"><X className="h-4 w-4" /></button>
        </header>

        <div className="mt-5 grid grid-cols-3 rounded-xl bg-ink-50 p-1 dark:bg-ink-800" role="tablist" aria-label="导入方式">
          {TAB_ITEMS.map((item) => (
            <button key={item.id} role="tab" aria-selected={tab === item.id} onClick={() => setTab(item.id)}
              className={`rounded-lg px-2 py-2 text-sm transition ${tab === item.id ? "bg-white font-medium shadow-sm dark:bg-ink-700" : "text-ink-500 hover:text-ink-900 dark:text-ink-300"}`}>
              {item.label}
            </button>
          ))}
        </div>

        {tab === "guide" && <div className="mt-5 space-y-3">
          <label className="block text-sm font-medium" htmlFor="guide-text">攻略正文</label>
          <textarea id="guide-text" value={guideText} maxLength={12000} onChange={(event) => { setGuideText(event.target.value); setGuideResult(null); }}
            placeholder="粘贴小红书、博客或游记内容…" className="input min-h-36 w-full resize-y" />
          <div className="flex items-end gap-3">
            <label className="min-w-0 flex-1 text-xs text-ink-500">目的地（可选）
              <input value={guideDestination} onChange={(event) => setGuideDestination(event.target.value)} placeholder="例如：上海" className="input mt-1 w-full" />
            </label>
            <button className="btn-primary shrink-0" onClick={() => void importGuide()} disabled={loading || !guideText.trim()}>
              {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}提取攻略
            </button>
          </div>
          {guideResult && <div className="space-y-3 rounded-xl border border-ink-100 p-3 dark:border-ink-700">
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <Preview label="目的地" value={guideResult.destination || "未识别"} />
              <Preview label="必去地点" value={guideResult.must_visit.join("、") || "未识别"} />
              <Preview label="饮食偏好" value={guideResult.food_preferences.join("、") || "未识别"} />
              <Preview label="旅行风格" value={guideResult.styles.join("、") || "未识别"} />
            </div>
            <button className="btn-accent w-full" onClick={() => sendPrompt(guideResult.suggested_prompt)} disabled={busy}>发送到聊天并规划</button>
          </div>}
        </div>}

        {tab === "booking" && <div className="mt-5 space-y-3">
          <label className="block text-sm font-medium" htmlFor="booking-text">订单或确认短信</label>
          <textarea id="booking-text" value={bookingText} maxLength={8000} onChange={(event) => { setBookingText(event.target.value); setBookingResult(null); }}
            placeholder="粘贴航班、12306 车票或酒店确认信息…" className="input min-h-36 w-full resize-y" />
          <div className="flex justify-end">
            <button className="btn-primary" onClick={() => void importBooking()} disabled={loading || !bookingText.trim()}>
              {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}提取订单
            </button>
          </div>
          {bookingResult && <div className="space-y-3 rounded-xl border border-ink-100 p-3 dark:border-ink-700">
            <dl className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              <Preview label="线路" value={[bookingResult.origin, bookingResult.destination].filter(Boolean).join(" → ") || "未识别"} />
              <Preview label="日期与天数" value={`${bookingResult.departure_date || "日期未识别"} · ${bookingResult.days} 天`} />
              <Preview label="到达时间" value={bookingResult.arrival_time || "未识别"} />
              <Preview label="返程出发" value={bookingResult.departure_time || "未识别"} />
              <Preview label="酒店" value={bookingResult.hotel_name || "未识别"} />
              <Preview label="交通" value={bookingResult.transport_note || "未识别"} />
            </dl>
            <button className="btn-accent w-full" onClick={() => sendPrompt(bookingResult.suggested_prompt)} disabled={busy}>发送到聊天并规划</button>
          </div>}
        </div>}

        {tab === "multi" && <div className="mt-5 space-y-4">
          <label className="block max-w-xs text-sm font-medium">出发日期
            <input type="date" value={departureDate} onChange={(event) => setDepartureDate(event.target.value)} className="input mt-1 w-full" />
          </label>
          <div className="space-y-2">
            {legs.map((leg, index) => <div key={index} className="grid grid-cols-[1fr_7rem_auto] items-end gap-2">
              <label className="text-xs text-ink-500">城市 {index + 1}
                <input value={leg.destination} onChange={(event) => setLegs((current) => current.map((item, i) => i === index ? { ...item, destination: event.target.value } : item))}
                  placeholder="例如：成都" className="input mt-1 w-full" />
              </label>
              <label className="text-xs text-ink-500">天数
                <input type="number" min={1} max={30} value={leg.days} onChange={(event) => setLegs((current) => current.map((item, i) => i === index ? { ...item, days: event.target.value } : item))}
                  className="input mt-1 w-full" />
              </label>
              {legs.length > 2 ? <button className="btn-ghost h-10 px-3 text-xs" onClick={() => setLegs((current) => current.filter((_, i) => i !== index))} aria-label={`删除城市 ${index + 1}`}>删除</button> : <span />}
            </div>)}
          </div>
          {legs.length < 4 && <button className="btn-ghost h-9 px-3 text-sm" onClick={() => setLegs((current) => [...current, { destination: "", days: "2" }])}><Plus className="h-4 w-4" />添加城市</button>}
          <p className="text-xs text-ink-400">总行程最多 30 天，城市间会自动加入转场提示。</p>
          <button className="btn-accent w-full" onClick={() => void planMultiCity()} disabled={loading || !departureDate}>
            {loading && <Loader2 className="h-4 w-4 animate-spin" />}生成联程并打开行程
          </button>
        </div>}
      </section>
    </div>
  );
}
