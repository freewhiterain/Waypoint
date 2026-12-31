"use client";

import { useState } from "react";
import { ChevronDown, Ticket } from "lucide-react";
import { request } from "@/api/client";
import styles from "./TrialPanel.module.css";

type Balance = { remaining: number; total: number; today: number; left: number; tasks: number; expires: number };
type Access = { owner: boolean; enabled: boolean; balance: Balance | null };

export function trialCall<T>(path: string, body?: unknown) {
  return request<T>(body ? "POST" : "GET", "/api/v1/users/trial" + path, body);
}

export const money = (value: number) => "¥" + (value / 1000000).toLocaleString("zh-CN", {
  minimumFractionDigits: 2, maximumFractionDigits: 6,
});

export default function TrialPanel() {
  const [data, setData] = useState<Access>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [code, setCode] = useState("");
  const b = data?.balance;

  async function refresh(redeem = false) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const result = redeem
        ? await trialCall<Access>("/redeem", {code: code.trim()})
        : await trialCall<Access>("");
      setData(result);
      if (redeem) setCode("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "暂时无法读取额度，请稍后重试");
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className={styles.panel} onToggle={event => {
      if (event.currentTarget.open) void refresh();
      else setCode("");
    }}>
      <summary>
        <Ticket size={18} aria-hidden /> AI 体验额度
        <ChevronDown size={16} aria-hidden />
      </summary>
      <div className={styles.content}>
        {busy && <p role="status">正在核对额度…</p>}
        {error && <p role="alert">{error}</p>}
        {data && <>
          <p>仅用于 WayPoint 的行程规划对话。{data.enabled ? "每个任务最多使用 ¥0.50。" : "体验暂未开放，基础功能可继续使用。"}</p>
          {b ? <>
            <div className={styles.row}><span>剩余额度</span><strong>{money(b.remaining)}</strong></div>
            <progress aria-label="剩余额度" value={b.remaining} max={b.total} />
            <p>今天可用 {money(b.today)} · 还可新开 {b.left} / {b.tasks} 个任务</p>
            <p>有效期至 {new Date(b.expires*1000).toLocaleString("zh-CN")}，余额含预留扣减。</p>
          </> : data.enabled && !data.owner && (
            <form className={styles.row} onSubmit={e=>{e.preventDefault();void refresh(true);}}>
              <input aria-label="体验邀请码" placeholder="输入一次性邀请码" value={code}
                maxLength={80} autoComplete="off" onChange={e=>setCode(e.target.value)} />
              <button type="submit" disabled={busy || code.trim().length<16}>兑换</button>
            </form>
          )}
        </>}
        <button className={styles.link} type="button" onClick={()=>void refresh()} disabled={busy}>刷新额度</button>
      </div>
    </details>
  );
}
