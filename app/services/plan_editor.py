"""Deterministic edits and fast alternatives for an already generated travel plan."""

from __future__ import annotations

from app.planning.output import finalize_plan
import hashlib
from typing import Literal

from app.agents.itinerary.repair import trim_to_budget
from app.agents.itinerary.rules import (
    _DINNER_WINDOW,
    _fits,
    _open_during,
    _open_for_lunch,
    _options,
    same_place,
)
from app.agents.itinerary.travel import TravelCosts
from app.agents.trip_cost import estimate_trip_cost
from app.places.catalog import named_by
from app.schemas.planning import (
    CandidateOption,
    ItineraryDay,
    TimeSlot,
    TravelPlanDraft,
    WorkerResult,
)

VariantMode = Literal["budget", "relaxed"]

_PERIOD_ORDER = {"morning": 0, "lunch": 1, "afternoon": 2, "late_afternoon": 3, "evening": 4, "night": 5}
_INDOOR_WORDS = (
    "博物馆", "博物院", "纪念馆", "文化馆", "美术馆", "艺术馆", "展览馆", "科技馆", "水族馆", "海洋馆",
    "商场", "购物中心", "商业中心", "百货", "蜡像馆", "剧院", "图书馆", "室内",
)
_OUTDOOR_WORDS = (
    "公园", "自然风光", "人文景观", "商业街", "步行街", "街区", "森林", "山", "湖", "海滩", "海岸", "湿地",
    "户外", "露天", "步道", "植物园", "动物园", "古镇", "园林", "长城", "江", "江滩", "岛", "外滩",
)
_FREE_WORDS = ("自由活动", "自由安排", "分区自由活动")


def _all_options(plan: TravelPlanDraft, workers: tuple[str, ...] = ("attractions", "food", "hotel")) -> list[tuple[str, CandidateOption]]:
    return [(result.worker, option) for result in plan.worker_results if result.worker in workers for option in result.options]


def _option_for_slot(plan: TravelPlanDraft, slot: TimeSlot, workers: tuple[str, ...] = ("attractions", "food")) -> tuple[str, CandidateOption] | None:
    matches = [(worker, option) for worker, option in _all_options(plan, workers) if option.name == slot.title]
    if not matches:
        return None
    preferred = "food" if slot.period in ("lunch", "evening") else "attractions"
    return next((item for item in matches if item[0] == preferred), matches[0])


def _hotel_id(plan: TravelPlanDraft) -> str | None:
    if not plan.itinerary:
        return None
    note = next((note for note in plan.itinerary[0].notes if note.startswith("住宿：")), "")
    name = note.removeprefix("住宿：").split("。", 1)[0]
    return next((option.id for worker, option in _all_options(plan, ("hotel",)) if option.name == name), None)


def _evidence_indexes(plan: TravelPlanDraft, option: CandidateOption) -> list[int]:
    indexes = {item.id: index for index, item in enumerate(plan.evidence) if item.id}
    return [indexes[item] for item in option.evidence_ids if item in indexes]


def _slot_for_option(plan: TravelPlanDraft, option: CandidateOption, period: str) -> TimeSlot:
    location = option.attributes.get("address") or option.attributes.get("location")
    return TimeSlot(
        period=period,
        title=option.name,
        description=option.description,
        location=str(location) if location else None,
        opening_window=str(option.attributes["opening_hours"]) if option.attributes.get("opening_hours") else None,
        estimated_cost=option.estimated_cost,
        evidence_indexes=_evidence_indexes(plan, option),
    )


def _recalculate_travel(plan: TravelPlanDraft) -> None:
    """Refresh each day's visible legs from its hotel through the listed places."""
    costs = TravelCosts(plan.worker_results)
    for day in plan.itinerary:
        previous = _hotel_id(plan)
        for index, slot in enumerate(day.slots):
            entry = _option_for_slot(plan, slot)
            if entry is None:
                day.slots[index] = slot.model_copy(update={"travel_minutes": None, "travel_mode": None})
                continue
            option = entry[1]
            minutes, mode = costs.leg(previous, option.id)
            day.slots[index] = slot.model_copy(update={"travel_minutes": minutes, "travel_mode": mode})
            previous = option.id


def _day(plan: TravelPlanDraft, day_number: object) -> ItineraryDay:
    if isinstance(day_number, bool):
        raise ValueError("day must be a 1-based itinerary day number")
    try:
        number = int(day_number)
    except (TypeError, ValueError) as exc:
        raise ValueError("day must be a 1-based itinerary day number") from exc
    if isinstance(day_number, float) and not day_number.is_integer():
        raise ValueError("day must be a 1-based itinerary day number")
    match = next((day for day in plan.itinerary if day.day == number), None)
    if match is None:
        raise ValueError(f"day {number} is not in the itinerary")
    return match


def _slot_index(day: ItineraryDay, value: object) -> int:
    if isinstance(value, bool):
        raise ValueError("slot_index must be a valid slot position")
    try:
        index = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("slot_index must be a valid slot position") from exc
    if isinstance(value, float) and not value.is_integer():
        raise ValueError("slot_index must be a valid slot position")
    if not 0 <= index < len(day.slots):
        raise ValueError(f"slot_index {index} is not in day {day.day}")
    return index


def _pinned(title: str, pinned_titles: object, city: str) -> bool:
    if not isinstance(pinned_titles, (list, tuple, set, frozenset)):
        return False
    return any(isinstance(item, str) and (item == title or same_place(title, item, city)) for item in pinned_titles)


def _is_free(title: str) -> bool:
    return any(word in title for word in _FREE_WORDS)


def _is_indoor(option: CandidateOption) -> bool:
    text = f"{option.name}{option.description}{option.category}{option.attributes.get('type') or ''}"
    return any(word in text for word in _INDOOR_WORDS)


def _is_outdoor(plan: TravelPlanDraft, slot: TimeSlot) -> bool:
    if slot.period not in ("morning", "afternoon", "late_afternoon") or _is_free(slot.title):
        return False
    match = _option_for_slot(plan, slot, ("attractions",))
    text = slot.title if match is None else f"{match[1].name}{match[1].description}{match[1].category}{match[1].attributes.get('type') or ''}"
    return any(word in text for word in _OUTDOOR_WORDS)


def _unused_option(plan: TravelPlanDraft, option: CandidateOption, skip: tuple[int, int] | None = None) -> bool:
    for day_index, day in enumerate(plan.itinerary):
        for slot_index, slot in enumerate(day.slots):
            if skip == (day_index, slot_index):
                continue
            if same_place(option.name, slot.title, plan.requirement.destination):
                return False
    return True


def _replace_slot(plan: TravelPlanDraft, day_index: int, slot_index: int, option: CandidateOption) -> None:
    day = plan.itinerary[day_index]
    day.slots[slot_index] = _slot_for_option(plan, option, day.slots[slot_index].period)


def _mutate(plan: TravelPlanDraft, action: str, payload: dict) -> TravelPlanDraft:
    if action == "replace_plan":
        replacement = TravelPlanDraft.model_validate(payload.get("plan"))
        return replacement.model_copy(deep=True)

    if action == "swap_days":
        first = _day(plan, payload.get("day_a"))
        second = _day(plan, payload.get("day_b"))
        hotel_note = next(
            (note for day in plan.itinerary for note in day.notes if note.startswith("住宿：")),
            None,
        )
        first.slots, second.slots = second.slots, first.slots
        first.notes, second.notes = second.notes, first.notes
        for day in plan.itinerary:
            day.notes = [note for note in day.notes if not note.startswith("住宿：")]
        if hotel_note and plan.itinerary:
            plan.itinerary[0].notes.insert(0, hotel_note)
    elif action in {"replace_slot", "remove_slot"}:
        target_day = _day(plan, payload.get("day"))
        day_index = plan.itinerary.index(target_day)
        slot_index = _slot_index(target_day, payload.get("slot_index"))
        target = target_day.slots[slot_index]
        if _pinned(target.title, payload.get("pinned_titles"), plan.requirement.destination):
            raise ValueError(f"{target.title} is pinned")
        if action == "remove_slot":
            target_day.slots.pop(slot_index)
        else:
            option_id = str(payload.get("option_id") or "")
            entry = next(
                ((worker, option) for worker, option in _all_options(plan, ("attractions", "food")) if option.id == option_id),
                None,
            )
            if entry is None:
                raise ValueError("option_id must identify an attraction or food candidate")
            worker, option = entry
            expected_worker = "food" if target.period in ("lunch", "evening") else "attractions"
            if worker != expected_worker:
                raise ValueError(f"{target.period} slots require a {expected_worker} candidate")
            if not _unused_option(plan, option, (day_index, slot_index)) or same_place(option.name, target.title, plan.requirement.destination):
                raise ValueError(f"{option.name} is already in the itinerary")
            _replace_slot(plan, day_index, slot_index, option)
    elif action == "plan_b_indoor":
        target_day = _day(plan, payload.get("day"))
        day_index = plan.itinerary.index(target_day)
        pinned_titles = payload.get("pinned_titles")
        outdoors = [
            index for index, slot in enumerate(target_day.slots)
            if _is_outdoor(plan, slot) and not _pinned(slot.title, pinned_titles, plan.requirement.destination)
        ]
        if outdoors:
            indoor = [option for worker, option in _all_options(plan, ("attractions",)) if worker == "attractions" and _is_indoor(option)]
            replaced = 0
            for slot_index in outdoors:
                available = [option for option in indoor if _unused_option(plan, option, (day_index, slot_index))]
                if not available:
                    if replaced == 0:
                        raise ValueError("no unused indoor attraction candidates are available")
                    break
                current = target_day.slots[slot_index]
                current_option = _option_for_slot(plan, current, ("attractions",))
                costs = TravelCosts(plan.worker_results)
                previous_id = _hotel_id(plan)
                for prior in reversed(target_day.slots[:slot_index]):
                    previous_option = _option_for_slot(plan, prior)
                    if previous_option:
                        previous_id = previous_option[1].id
                        break
                best = min(available, key=lambda option: (costs.cost(previous_id, option.id), option.id))
                if current_option and same_place(current_option[1].name, best.name, plan.requirement.destination):
                    continue
                _replace_slot(plan, day_index, slot_index, best)
                replaced += 1
                indoor = [item for item in indoor if item.id != best.id]
    elif action == "plan_b_halfday":
        target_day = _day(plan, payload.get("day"))
        target_day.slots = [
            slot for slot in target_day.slots
            if slot.period != "morning" or _pinned(slot.title, payload.get("pinned_titles"), plan.requirement.destination)
        ]
    elif action == "add_custom_stop":
        _add_custom_stop(plan, payload)
    else:
        raise ValueError(f"unsupported plan mutation: {action}")

    _recalculate_travel(plan)
    return plan


def _add_custom_stop(plan: TravelPlanDraft, payload: dict) -> None:
    day = _day(plan, payload.get("day"))
    period = str(payload.get("period") or "").strip()
    if period not in _PERIOD_ORDER:
        raise ValueError("period must be morning, lunch, afternoon, late_afternoon, evening, or night")
    name = str(payload.get("name") or "").strip()
    if not name:
        raise ValueError("custom stop name is required")
    if any(name.casefold() == slot.title.casefold() for slot in day.slots):
        raise ValueError(f"{name} is already in day {day.day}")
    worker = str(payload.get("worker") or ("food" if period in ("lunch", "evening") else "attractions"))
    if worker not in ("attractions", "food"):
        raise ValueError("custom stop worker must be attractions or food")

    latitude = payload.get("latitude")
    longitude = payload.get("longitude")
    if (latitude is None) != (longitude is None):
        raise ValueError("latitude and longitude must be supplied together")
    attributes: dict[str, object] = {"custom_stop": True}
    if latitude is not None and longitude is not None:
        try:
            latitude, longitude = float(latitude), float(longitude)
        except (TypeError, ValueError) as exc:
            raise ValueError("custom stop coordinates must be numbers") from exc
        if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
            raise ValueError("custom stop coordinates are out of range")
        attributes.update(latitude=latitude, longitude=longitude)
    address = str(payload.get("address") or "").strip()
    if address:
        attributes["address"] = address
    description = str(payload.get("description") or "").strip()
    if address and address not in description:
        description = f"{description} 地址：{address}".strip()
    estimated_cost = payload.get("estimated_cost")
    if estimated_cost is not None:
        try:
            estimated_cost = float(estimated_cost)
        except (TypeError, ValueError) as exc:
            raise ValueError("estimated_cost must be a number") from exc
        if estimated_cost < 0:
            raise ValueError("estimated_cost must be non-negative")
    signature = "|".join((str(day.day), day.date.isoformat(), period, worker, name, str(latitude), str(longitude)))
    option_id = "custom-" + hashlib.sha256(signature.encode("utf-8")).hexdigest()[:20]
    option = CandidateOption(
        id=option_id,
        name=name,
        category=str(payload.get("category") or worker),
        description=description,
        estimated_cost=estimated_cost,
        attributes=attributes,
    )
    result = next((item for item in plan.worker_results if item.worker == worker), None)
    if result is None:
        result = WorkerResult(task_id=f"custom-{worker}", worker=worker, status="completed", summary="用户添加的地点")
        plan.worker_results.append(result)
    if not any(item.id == option.id for item in result.options):
        result.options.append(option)

    custom_slot = _slot_for_option(plan, option, period)
    order = _PERIOD_ORDER[period]
    replace_index = next(
        (index for index, slot in enumerate(day.slots) if slot.period == period and _is_free(slot.title)),
        None,
    )
    if replace_index is not None:
        day.slots[replace_index] = custom_slot
        return
    index = next((i for i, slot in enumerate(day.slots) if _PERIOD_ORDER[slot.period] > order), len(day.slots))
    while index < len(day.slots) and _PERIOD_ORDER[day.slots[index].period] == order:
        index += 1
    day.slots.insert(index, custom_slot)


def mutate_plan(plan: TravelPlanDraft, action: str, payload: dict) -> TravelPlanDraft:
    """Apply one predictable UI edit to a deep copy of a travel plan."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    return finalize_plan(_mutate(plan.model_copy(deep=True), action, payload))


def _current_hotel(plan: TravelPlanDraft) -> CandidateOption | None:
    name = ""
    if plan.itinerary:
        note = next((note for note in plan.itinerary[0].notes if note.startswith("住宿：")), "")
        name = note.removeprefix("住宿：").split("。", 1)[0]
    return next((option for worker, option in _all_options(plan, ("hotel",)) if option.name == name), None)


def _set_hotel(plan: TravelPlanDraft, hotel: CandidateOption) -> None:
    if not plan.itinerary:
        return
    note = f"住宿：{hotel.name}。"
    if hotel.estimated_cost is not None:
        note += f"参考价 ¥{hotel.estimated_cost:g}/晚。"
    else:
        note += "价格和房态请在订房平台确认。"
    notes = plan.itinerary[0].notes
    existing = next((i for i, item in enumerate(notes) if item.startswith("住宿：")), None)
    if existing is None:
        notes.insert(0, note)
    else:
        notes[existing] = note


def _cheaper_slots(plan: TravelPlanDraft) -> None:
    costs = TravelCosts(plan.worker_results)
    for day_index, day in enumerate(plan.itinerary):
        for slot_index, slot in enumerate(list(day.slots)):
            entry = _option_for_slot(plan, slot, ("attractions", "food"))
            if entry is None or slot.estimated_cost is None or named_by(slot.title, plan.requirement.must_visit):
                continue
            worker, _ = entry
            pool = [option for result in plan.worker_results if result.worker == worker for option in result.options]
            previous_id = _hotel_id(plan)
            next_id = None
            for prior in reversed(day.slots[:slot_index]):
                previous = _option_for_slot(plan, prior)
                if previous:
                    previous_id = previous[1].id
                    break
            for following in day.slots[slot_index + 1:]:
                following_option = _option_for_slot(plan, following)
                if following_option:
                    next_id = following_option[1].id
                    break
            available = []
            for option in pool:
                if option.estimated_cost is None or option.estimated_cost >= slot.estimated_cost:
                    continue
                if not _unused_option(plan, option, (day_index, slot_index)):
                    continue
                if worker == "attractions" and slot.period in ("morning", "afternoon", "late_afternoon") and not _fits(option, slot.period):
                    continue
                if worker == "food":
                    if slot.period == "lunch" and not _open_for_lunch(option):
                        continue
                    if slot.period == "evening" and not _open_during(option, _DINNER_WINDOW):
                        continue
                if previous_id and costs.cost(previous_id, option.id) > 75:
                    continue
                if next_id and costs.cost(option.id, next_id) > 75:
                    continue
                available.append(option)
            if available:
                best = min(available, key=lambda option: (option.estimated_cost or 0, costs.cost(previous_id, option.id), option.id))
                _replace_slot(plan, day_index, slot_index, best)


def generate_variant_plan(plan: TravelPlanDraft, mode: VariantMode) -> TravelPlanDraft:
    """Create a quick deterministic alternative using only existing candidates."""
    if mode not in ("budget", "relaxed"):
        raise ValueError("mode must be budget or relaxed")
    variant = plan.model_copy(deep=True)
    if mode == "relaxed":
        for day in variant.itinerary:
            attraction_indexes = []
            for index, slot in enumerate(day.slots):
                entry = _option_for_slot(variant, slot)
                is_attraction = entry is not None and entry[0] == "attractions"
                is_unmapped_sight = (
                    entry is None
                    and slot.period in ("morning", "afternoon", "late_afternoon", "night")
                    and not _is_free(slot.title)
                )
                if is_attraction or is_unmapped_sight:
                    attraction_indexes.append(index)
            must_indexes = [index for index in attraction_indexes if named_by(day.slots[index].title, variant.requirement.must_visit)]
            keep = set((must_indexes or attraction_indexes[:1])[:1])
            day.slots = [slot for index, slot in enumerate(day.slots) if index not in attraction_indexes or index in keep]
    else:
        current = _current_hotel(variant)
        if current and current.estimated_cost is not None:
            hotels = [option for option in _options(variant.worker_results, "hotel") if option.estimated_cost is not None and option.estimated_cost < current.estimated_cost]
            if hotels:
                _set_hotel(variant, min(hotels, key=lambda option: (option.estimated_cost or 0, option.id)))
        _cheaper_slots(variant)
        if variant.requirement.budget is not None:
            hotel = _current_hotel(variant)
            estimate = estimate_trip_cost(variant.requirement, variant.itinerary, hotel.estimated_cost if hotel else None)
            if estimate.total > variant.requirement.budget:
                variant.itinerary = trim_to_budget(variant.requirement, variant.worker_results, variant.itinerary, hotel, TravelCosts(variant.worker_results))
    _recalculate_travel(variant)
    return finalize_plan(variant)


__all__ = ["VariantMode", "generate_variant_plan", "mutate_plan"]
