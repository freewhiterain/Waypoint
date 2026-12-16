"""Final review of the delivered itinerary, independent of how it was generated."""

import re
from collections.abc import Iterable
from datetime import timedelta

from app.agents.trip_cost import estimate_trip_cost, hotel_price
from app.places.identity import place_key
from app.schemas.planning import TimeSlot, TravelPlanDraft


def _short_list(items: Iterable[str]) -> str:
    names = list(dict.fromkeys(items))
    return "、".join(names[:3]) + (f"等 {len(names)} 项" if len(names) > 3 else "")


def _conflicts(names: list[str], stops: set[str], *, required: bool) -> str:
    issues = {}
    for name in names:
        key = place_key(name)
        if key and (key in stops) != required:
            issues.setdefault(key, name.strip())
    return _short_list(issues.values())


def _is_stop(slot: TimeSlot) -> bool:
    title = slot.title.strip()
    return (
        bool(title)
        and not title.startswith(("自由活动", "自由安排", "自行安排"))
        and title
        not in {
            "休息",
            "回酒店休息",
            "交通",
            "返程",
            "午餐",
            "晚餐",
            "住宿",
            "待定",
        }
    )


def _unverified(plan: TravelPlanDraft, sights: dict[str, str]) -> str:
    """A visit may be linked through a candidate even when its slot has no indexes."""
    if not sights:
        return ""
    results = [r for r in plan.worker_results if r.worker == "attractions" and not r.is_mock]
    sources = [*plan.evidence, *(e for r in results for e in r.evidence)]
    usable = [e for e in sources if e.source.strip() and e.content.strip() and e.confidence > 0]
    ids = {e.id for e in usable if e.id}
    linked = {
        place_key(o.name) for r in results for o in r.options if ids.intersection(o.evidence_ids)
    }
    # Keep the whole place name. A mention in the address of a different POI
    # (e.g. 西湖区 or 西湖文化广场) is not a source for a visit to 西湖.
    for source in usable:
        if sights.keys() <= linked:
            break
        for key in ("name", "place_name", "title"):
            value = source.metadata.get(key)
            if isinstance(value, str) and value.strip():
                linked.add(place_key(value))
        for field in re.split(r"[^\w· ]|位于|开放时间|营业时间|门票", source.content):
            if 2 <= len(field) <= 80:
                linked.add(place_key(field))
    return _short_list(name for key, name in sights.items() if key not in linked)


def _budget_warning(plan: TravelPlanDraft) -> str | None:
    req = plan.requirement
    if req.budget is None:
        return None
    room = hotel_price(plan.itinerary, plan.worker_results)
    cost = estimate_trip_cost(req, plan.itinerary, room)
    if cost.total > req.budget + 1e-6:
        return (
            f"已知费用约 ¥{cost.total:,.2f}，超过总预算 ¥{req.budget:,.2f}，"
            "建议调整住宿、餐饮或收费项目。"
        )
    missing = []
    if cost.unknown:
        missing.append(f"{cost.unknown} 项费用")
    if req.days > 1 and room is None:
        missing.append("住宿")
    if missing:
        return f"{'和'.join(missing)}的价格未确认，请核实后再判断是否在预算内。"
    return None


def review_plan(plan: TravelPlanDraft) -> list[str]:
    """Return only additional, grouped warnings. Leave the draft and sources intact."""
    req = plan.requirement
    warnings = []
    expected = [(i + 1, req.departure_date + timedelta(days=i)) for i in range(req.days)]
    if [(d.day, d.date) for d in plan.itinerary] != expected:
        warnings.append(
            f"行程日期与出行要求不一致，请核对从 {req.departure_date} 起的 {req.days} 天。"
        )

    stops = set()
    sights = {}
    gaps = []
    for day in plan.itinerary:
        previous = None
        for slot in day.slots:
            if not _is_stop(slot):
                continue
            title = slot.title.strip()
            place = place_key(title)
            if not place:
                continue
            stops.add(place)
            if slot.location and (location := place_key(slot.location)):
                stops.add(location)
            if slot.period not in ("lunch", "evening"):
                sights[place] = title
            if previous and previous != place and slot.travel_minutes is None:
                gaps.append(f"第 {day.day} 天")
            previous = place

    missing = _conflicts(req.must_visit, stops, required=True)
    avoided = _conflicts(req.avoid_places, stops, required=False)
    if missing:
        warnings.append(f"必去地点尚未排入行程（{missing}），请调整时间或换入这些地点。")
    if avoided:
        warnings.append(f"行程仍包含要求避开的地点（{avoided}），请替换或移除。")
    if unsupported := _unverified(plan, sights):
        warnings.append(f"未找到可核实的景点依据（{unsupported}），请确认开放信息后再出发。")
    if gaps:
        warnings.append(f"{_short_list(gaps)}的部分路程用时未知，请用地图核对并预留交通时间。")
    if warning := _budget_warning(plan):
        warnings.append(warning)
    return [w for w in warnings if w not in plan.warnings]
