"""One trip's conversational state. Never promote chat input to account memory."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from app.services.trip_times import extract_trip_times

if TYPE_CHECKING:
    from app.schemas.slots import TripSlots

CORE = ("destination", "departure_date", "days")
TIMES = ("arrival_time", "departure_time")
CITY_FACTS = (*TIMES, "must_visit", "avoid_places", "relaxed_days", "assumptions", "next_legs")
_EDITABLE = (*TIMES, "adults", "children", "budget")
_PACE = {"慢游", "特种兵", "标准", "轻松", "休闲", "悠闲", "舒缓", "慢节奏", "紧凑", "高强度"}
_TOPICS = {"吃货": {"吃货", "美食"}, "亲子": {"亲子", "亲子游"}, "银发": {"银发", "银发游"}}


def city_key(city: object) -> str:
    return str(city or "").strip().removesuffix("市").casefold()


def changed_city(previous: object, current: object) -> bool:
    return bool(previous and current and city_key(previous) != city_key(current))


def bound_to_trip(
    values: Mapping[str, Any], old_city: object, city: object, days: int | None
) -> dict:
    result = dict(values)
    if changed_city(old_city, city):
        for key in CITY_FACTS:
            result.pop(key, None)
    if days and isinstance(result.get("relaxed_days"), list):
        result["relaxed_days"] = sorted(
            {day for day in result["relaxed_days"] if type(day) is int and 1 <= day <= days}
        )
    if city_key(city) == city_key(result.get("origin")):
        result.pop("origin", None)
    return result


def apply_edits(values: dict, details: dict) -> dict:
    """Apply confirmed choices to either the request or its conversation snapshot."""
    edits = {k: details[k] for k in _EDITABLE if k in details}
    if selected := details.get("style"):
        same_kind = _TOPICS.get(selected, _PACE)
        prior = values.get("styles", [])
        edits["styles"] = [
            selected,
            *(s for s in prior if s.strip().removeprefix("节奏") not in same_kind),
        ]
        # An explicit pace replaces a trip-wide instruction. A selected rest day
        # remains a separate request, even on an otherwise busy itinerary.
        if selected in {"特种兵", "标准"} and len(values.get("relaxed_days", [])) == values.get(
            "days"
        ):
            edits["relaxed_days"] = []
    return {**values, **edits}


def remember_times(previous: TripSlots, updated: TripSlots, *, user_text: str) -> TripSlots:
    if changed_city(previous.destination, updated.destination):
        times = dict.fromkeys(TIMES)
    else:
        times = {key: getattr(previous, key) for key in TIMES}
    times.update(extract_trip_times(user_text))
    return updated.model_copy(update=times)


def confirm_trip(previous: TripSlots, form: dict) -> TripSlots:
    trip = bound_to_trip(
        previous.model_dump(), previous.destination, form.get("destination"), form.get("days")
    )
    trip.update({k: form[k] for k in CORE if k in form})
    trip = apply_edits(trip, form.get("details") or {})
    trip["suggested_destinations"] = []
    return type(previous).model_validate(trip)
