"use client";

import { useEffect, useState } from "react";
import { money, trialCall } from "./trialClient";
import styles from "./TrialPanel.module.css";

const names = {waypoint: "WayPoint", lockoffer: "LockOffer", all: "两站"};
type Site = "waypoint" | "lockoffer";
type Ticket = {
  id: string; site: Site; uid: string | null; credit: number; spent: number;
  revoked: number; expires: number; used: number; tasks: number;
};
type Summary = {
  paused: string[]; level: number; monthly: number; daily: number;
  stats: {site: Site; monthly: number; daily: number; uncertain: number; pending: number; calls: number}[];
  tickets: Ticket[]; more: boolean;
  recent: {action: string; created: number; site: Site; target: string}[];
};
const actions: Record<string, string> = {
  pause:"暂停",resume:"恢复",revoke:"撤销",issue:"签发",redeem:"兑换",credit:"调整总额",
};

export default function TrialAdmin() {
  const [info,setInfo] = useState<Summary>();
  const [page,setPage] = useState(0);
  const [code,setCode] = useState("");
  const [busy,setBusy] = useState(false);
  const [message,setMessage] = useState("");

  async function load(index: number) {
    const result = await trialCall<Summary>("/admin?page="+index);
    setInfo(result);
    setPage(index);
  }

  async function run(action: string, body?: unknown, index=page) {
    setBusy(true);
    setMessage("");
    try {
      if (action) {
        const result = await trialCall<{code?:string}>("/"+action, body);
        if (result.code) setCode(result.code);
        setMessage("操作已保存");
      }
      await load(index);
    } catch(e) {
      setMessage(e instanceof Error ? e.message : "暂时无法更新，请刷新");
    } finally {
      setBusy(false);
    }
  }

  useEffect(()=>{void run("",undefined,0);},[]);
  const spent = info?.stats.reduce((total,s)=>total+s.monthly,0) ?? 0;
  return (
    <section className={styles.admin} aria-label="体验管理">
      <div className={styles.row}>
        <strong>体验管理</strong>
        <button className={styles.link} type="button" disabled={busy} onClick={()=>void run("")}>更新用量</button>
      </div>
      {message && <p role="status">{message}</p>}
      {info && <>
        <div className={styles.row}>
          <span>两站本月 · 含预留</span><strong>{money(spent)} / {money(info.monthly)}</strong>
        </div>
        <progress aria-label="两站本月已用" value={spent} max={info.monthly} />
        {info.level>0 && <p role="alert">本月预留曾达到 {info.level}% 告警线</p>}
        {(["all","waypoint","lockoffer"] as const).map(site=>{
          const stat=info.stats.find(s=>s.site===site);
          const paused=info.paused.includes(site);
          return <div key={site} className={styles.row}>
            <div><b>{names[site]}</b>
              {site!=="all" && <p>今日 {money(stat?.daily??0)} / {money(info.daily)} · 本月 {money(stat?.monthly??0)}</p>}
              {stat && <p>{stat.calls} 次调用 · {stat.pending} 笔预留 · {stat.uncertain} 笔用量不明</p>}
            </div>
            <button type="button" disabled={busy} className={site==="all"&&!paused?styles.stop:""}
              onClick={()=>void run("switch",{site,paused:!paused})}>
              {paused?"恢复":"暂停"}{site==="all"?"两站":""}
            </button>
          </div>;
        })}
        <p>暂停仅阻止新的体验请求。已发出的请求仍会结算。</p>
        <form className={styles.row} onSubmit={e=>{
          e.preventDefault();
          const fields=new FormData(e.currentTarget);
          void run("issue",{site:fields.get("site"),cents:Math.round(Number(fields.get("amount"))*100)},0);
        }}>
          <select name="site" aria-label="邀请站点">
            <option value="waypoint">WayPoint · 5 次</option>
            <option value="lockoffer">LockOffer · 3 场</option>
          </select>
          <input name="amount" required aria-label="体验总额（元）" type="number" min=".01" max="3" step=".01" defaultValue="3" />
          <button type="submit" disabled={busy||!!code}>生成邀请码</button>
        </form>
        {code && <div className={styles.secret}>
          <p>7 天内有效，仅显示一次。请复制后妥善保管。</p>
          <code>{code}</code>
          <button type="button" className={styles.link} onClick={()=>setCode("")}>已保存，隐藏</button>
        </div>}
        <b>邀请记录</b>
        {!info.tickets.length && <p>还没有发出邀请</p>}
        {info.tickets.map(t=>{
          const expired=t.expires*1000<=Date.now();
          const label=t.revoked?"已撤销":expired?"已过期":t.uid?"已兑换":"待领取";
          return <article className={styles.entry} key={t.id}>
            <div className={styles.row}>
              <b>{names[t.site]} · {label}</b>
              <span>{money(t.spent)} / {money(t.credit)}</span>
            </div>
            <p>编号 {t.id.slice(0,8)} · 已用 {t.used}/{t.tasks} · {new Date(t.expires*1000).toLocaleDateString("zh-CN")} 到期</p>
            {t.uid && <p>账号 {t.uid}</p>}
            {!t.revoked && !expired && <form className={styles.row} onSubmit={e=>{
              e.preventDefault();
              const amount=new FormData(e.currentTarget).get("amount");
              void run("credit",{ticket:t.id,cents:Math.round(Number(amount)*100)});
            }}>
              <input key={t.credit} required type="number" aria-label="调整总额（元）" name="amount" min=".01" max="3" step=".01" defaultValue={t.credit/1000000} />
              <button type="submit" disabled={busy}>调整总额</button>
              <button type="button" className={styles.link} disabled={busy}
                onClick={()=>{if(window.confirm("撤销后不能恢复，确认撤销这份邀请？"))void run("revoke",{ticket:t.id});}}>撤销</button>
            </form>}
          </article>;
        })}
        {(page>0||info.more) && <div className={styles.row}>
          <button type="button" className={styles.link} disabled={busy||!page} onClick={()=>void run("",undefined,page-1)}>上一页</button>
          <button type="button" className={styles.link} disabled={busy||!info.more} onClick={()=>void run("",undefined,page+1)}>下一页</button>
        </div>}
        <details><summary>最近操作</summary>{info.recent.map((a,i)=>
          <p key={i}>{new Date(a.created*1000).toLocaleString("zh-CN")} · {names[a.site]} · {actions[a.action]} · {a.target.slice(0,8)}</p>
        )}</details>
      </>}
    </section>
  );
}
