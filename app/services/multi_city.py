"""Sequential, deterministic combination of two to four city itineraries."""

from __future__ import annotations

from app.planning.output import finalize_plan
import inspect
from datetime import date, timedelta
from typing import Any, Awaitable, Callable

from app.agents.factory import run_travel_planning
from app.schemas.planning import Evidence, TravelPlanDraft, TravelRequirement


def _leg_values(leg: Any) -> tuple[str, int, str | None]:
    if isinstance(leg, dict):
        city = leg.get("destination") or leg.get("city")
        days = leg.get("days")
        origin = leg.get("origin")
    else:
        city = getattr(leg, "destination", None) or getattr(leg, "city", None)
        days = getattr(leg, "days", None)
        origin = getattr(leg, "origin", None)
    if not isinstance(city, str) or not city.strip():
        raise ValueError("每段行程都需要目的城市")
    if not isinstance(days, int) or isinstance(days, bool) or days < 1 or days > 30:
        raise ValueError("每段行程天数必须在 1 到 30 天之间")
    return city.strip(), days, origin.strip() if isinstance(origin, str) and origin.strip() else None


async def run_multi_city_planning(
    legs,
    departure_date: date,
    base_requirement: TravelRequirement,
    runner: Callable[..., Awaitable[TravelPlanDraft]] = run_travel_planning,
) -> TravelPlanDraft:
    """按日期顺序规划 2~4 座城市，并合并为一个行程草稿。"""
    if not 2 <= len(legs) <= 4:
        raise ValueError("多城联程需要 2 到 4 段城市行程")
    normalized = [_leg_values(leg) for leg in legs]
    total_days = sum(days for _, days, _ in normalized)
    if total_days > 30:
        raise ValueError("多城联程总天数不能超过 30 天")

    itinerary = []
    worker_results = []
    evidence: list[Evidence] = []
    warnings: list[str] = []
    elapsed = 0
    previous_city: str | None = None
    degraded_reason = None
    for leg_index, (city, days, leg_origin) in enumerate(normalized):
        origin = leg_origin or previous_city or base_requirement.origin
        requirement = base_requirement.model_copy(update={
            "origin": origin if origin != city else None,
            "destination": city,
            "departure_date": departure_date + timedelta(days=elapsed),
            "days": days,
            "arrival_time": base_requirement.arrival_time if leg_index == 0 else None,
            "departure_time": base_requirement.departure_time if leg_index == len(normalized) - 1 else None,
        })
        value = runner(requirement)
        draft = await value if inspect.isawaitable(value) else value
        if not isinstance(draft, TravelPlanDraft):
            draft = TravelPlanDraft.model_validate(draft)
        renumbered = [day.model_copy(update={"day": elapsed + index + 1}) for index, day in enumerate(draft.itinerary)]
        if leg_index and renumbered:
            renumbered[0].notes.append(f"跨城转场：从 {previous_city} 前往 {city}")
        itinerary.extend(renumbered)
        worker_results.extend(
            result.model_copy(update={
                "task_id": f"leg{leg_index + 1}:{result.task_id}",
                "summary": f"[{city}] {result.summary}",
            })
            for result in draft.worker_results
        )
        for item in draft.evidence:
            metadata = {**item.metadata, "leg_city": city}
            evidence.append(item.model_copy(update={
                "id": f"leg{leg_index + 1}:{item.id}" if item.id else None,
                "metadata": metadata,
            }))
        warnings.extend(f"[{city}] {warning}" for warning in draft.warnings)
        degraded_reason = degraded_reason or draft.degraded_reason
        previous_city = city
        elapsed += days

    requirement = base_requirement.model_copy(update={
        "destination": " → ".join(city for city, _, _ in normalized),
        "departure_date": departure_date,
        "days": total_days,
    })
    return finalize_plan(TravelPlanDraft(
        requirement=requirement,
        itinerary=itinerary,
        worker_results=worker_results,
        evidence=evidence,
        warnings=list(dict.fromkeys(warnings)),
        status="degraded" if degraded_reason else "draft",
        degraded_reason=degraded_reason,
    ))
