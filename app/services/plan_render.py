"""把行程草稿渲染成展示给用户的 Markdown，并把内部告警码翻译成用户能看懂的说明。"""

from __future__ import annotations

import re

from app.agents.trip_cost import estimate_trip_cost, hotel_price
from app.schemas.planning import TravelPlanDraft


_WORKER_LABELS = {"attractions": "景点", "hotel": "住宿", "food": "美食", "weather": "天气", "transport": "交通"}
_WARNING_TEXT = {
    "travel_time_estimated:no_route_data": "部分地点之间没有查到真实交通耗时，顺序按所在区域粗略安排。",
    "planning_degraded:provider_degraded": "部分信息来源不可用，行程基于现有资料生成。",
    "itinerary_selection_fallback:llm_failed": "智能选点暂时不可用，本次按固定规则选点。",
}
_FALLBACK_CODE = "itinerary_selection_fallback:llm_failed"
_FALLBACK_REASON = "itinerary_selection_fallback_reason:"
_NO_EVIDENCE = re.compile(r"^No (?:evidence is available|provider returned evidence) for (\w+)\.$")
_MAX_USER_WARNINGS = 6
# 子 Agent 模型写的备注（"证据未提供……"）每份行程能有七八条，读起来像审计日志，只留几条。
_MAX_MODEL_NOTES = 3


def user_facing_warnings(warnings: list[str]) -> list[str]:
    """把内部告警整理成给用户看的中文说明：翻译已知代码，丢掉只对开发者有意义的条目。

    已知代码的翻译排在前面，模型写的中文备注排在后面且最多 _MAX_MODEL_NOTES 条。
    """
    known: list[str] = []
    notes: list[str] = []
    reason = next((w[len(_FALLBACK_REASON):] for w in warnings if w.startswith(_FALLBACK_REASON)), None)
    for warning in warnings:
        if warning.startswith(_FALLBACK_REASON):
            continue
        text = _WARNING_TEXT.get(warning)
        if warning == _FALLBACK_CODE and reason:
            text = f"智能选点暂时不可用（{reason}），本次按固定规则选点。"
        if text is None and warning.startswith("itinerary_constraint:"):
            text = warning.split(":", 2)[-1]
        if text is None and (match := _NO_EVIDENCE.match(warning)):
            text = f"没有查到{_WORKER_LABELS.get(match.group(1), match.group(1))}的资料。"
        if text is not None:
            if text not in known:
                known.append(text)
            continue
        # 其余英文或代码形式的告警（去重、证据校验的过程记录）不展示；模型写的中文说明保留，
        # 但夹着 opening_hours 这类内部字段名的不给用户看。
        chinese = len(re.findall(r"[一-鿿]", warning))
        internal = re.search(r"[a-z]+_[a-z_]+", warning)
        if chinese >= max(4, len(warning) // 4) and not internal and warning not in notes:
            notes.append(warning)
    return (known + notes[:_MAX_MODEL_NOTES])[:_MAX_USER_WARNINGS]


def _budget_line(draft: TravelPlanDraft) -> str:
    cost = estimate_trip_cost(draft.requirement, draft.itinerary, hotel_price(draft.itinerary, draft.worker_results))
    budget = draft.requirement.budget or 0
    if cost.total > budget:
        verdict = f"超出 {cost.total - budget:.0f} 元"
        if cost.unknown:
            verdict += f"（另有 {cost.unknown} 处价格待确认）"
    elif cost.unknown:
        verdict = f"已知费用在预算内（另有 {cost.unknown} 处价格待确认）"
    else:
        verdict = "在预算内"
    parts = f"门票 {cost.tickets:.0f} · 餐饮 {cost.meals:.0f} · 住宿 {cost.hotel:.0f}"
    return f"**预算**：{budget:.0f} 元，预计约 {cost.total:.0f} 元（{parts}），{verdict}。不含往返交通。"


def has_concrete_places(draft: TravelPlanDraft) -> bool:
    """行程里至少有一个具体地点；每个时段都是"自由活动/自由安排晚餐"时等于没排出来。"""
    return any(
        not slot.title.startswith("自由") and not slot.title.endswith("分区自由活动")
        for day in draft.itinerary
        for slot in day.slots
    )


def _render_unplannable(draft: TravelPlanDraft) -> str:
    """一个具体地点都没查到时，不拿一份每天"自由活动"的空行程充数，直接说明原因和出路。"""
    from app.places.catalog import get_place_catalog

    requirement = draft.requirement
    covered = "、".join(get_place_catalog().cities())
    lines = [
        f"# {requirement.destination}{requirement.days}日行程：这次没能排出来",
        "",
        f"联网搜索这次没有查到{requirement.destination}具体的景点和餐厅资料，硬排只会是每天“自由活动”，所以先不给你一份空行程。",
        "",
        "- 可以稍后再试一次，搜索服务可能暂时受限",
        f"- 这些城市有内置地点库，不依赖联网搜索：{covered}",
    ]
    weather = [
        f"- 第{day.day}天 · {day.date.isoformat()}：{note.removeprefix('天气：')}"
        for day in draft.itinerary
        for note in day.notes
        if note.startswith("天气：")
    ]
    if weather:
        lines.extend(["", "## 查到的天气", *weather])
    notices = user_facing_warnings(draft.warnings)
    if notices:
        lines.extend(["", "## 数据说明", *(f"- {notice}" for notice in notices)])
    return "\n".join(lines)


def render_plan_markdown(draft: TravelPlanDraft) -> str:
    if draft.itinerary and not has_concrete_places(draft):
        return _render_unplannable(draft)
    lines = [f"# {draft.requirement.destination}{draft.requirement.days}日行程草稿", ""]
    if draft.requirement.budget:
        lines.extend([_budget_line(draft), ""])
    if draft.requirement.assumptions:
        lines.append("## 假设说明")
        lines.extend(f"- {assumption}" for assumption in draft.requirement.assumptions)
        lines.append("")
    for day in draft.itinerary:
        lines.append(f"## 第{day.day}天 · {day.date.isoformat()}")
        for label in ("天气", "住宿", "交通"):
            lines.extend(f"- **{label}**：{note.removeprefix(label + '：')}" for note in day.notes if note.startswith(label + "："))
        labels = {"morning": "上午", "lunch": "中午", "afternoon": "下午", "late_afternoon": "傍晚", "evening": "晚上", "night": "夜间"}
        for slot in day.slots:
            lines.append(f"- **{labels[slot.period]}**：{slot.title}。{slot.description}")
        lines.append("")
    notices = user_facing_warnings(draft.warnings)
    if notices:
        lines.append("## 数据说明")
        lines.extend(f"- {notice}" for notice in notices)
    lines.append("\n当前为可编辑规划草稿，不包含下单、预订或支付服务。")
    return "\n".join(lines)
