"""Apply the known first arrival and final departure to a draft itinerary."""

import re

from app.places.identity import place_key
from app.schemas.planning import ItineraryDay, TimeSlot, TravelRequirement

# Local time bands, not exact appointments. Allow room for a short stop and
# any known inbound travel, without inventing a transfer to a train or airport.
_PERIODS = {
    "morning": (9 * 60, 12 * 60),
    "lunch": (11 * 60 + 30, 14 * 60),
    "afternoon": (13 * 60, 17 * 60),
    "late_afternoon": (16 * 60, 18 * 60),
    "evening": (18 * 60, 21 * 60),
    "night": (20 * 60, 24 * 60),
}
_MIN_STOP = 30
_DEPARTURE_BUFFER = 30  # Minimum slack only, not an estimate of airport/station travel.
_TIME = r"((?:[01]?\d|2[0-3]):[0-5]\d|24:00)"
_RANGE = re.compile(rf"\s*{_TIME}\s*[-—–~～至]\s*{_TIME}\s*")


def _minutes(clock: str) -> int:
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


def _opening_hours(text: str | None) -> list[tuple[int, int]]:
    # Treat free-form descriptions conservatively. A single explicit range
    # may cross midnight, e.g. a restaurant serving from 18:00 to 01:00.
    match = _RANGE.fullmatch(text or "")
    if match:
        start, end = map(_minutes, match.groups())
        if start < end:
            return [(start, end)]
        if start > end:
            return [(0, end), (start, 24 * 60)]
    return [(0, 24 * 60)]


def _finish(slot: TimeSlot, cursor: int, cutoff: int) -> int | None:
    start, end = _PERIODS[slot.period]
    # Reserve early checkout mornings for departure when no full hour remains.
    if slot.period == "morning" and cutoff <= start + 60:
        return None
    ready = cursor + (slot.travel_minutes or 0)
    for opens, closes in _opening_hours(slot.opening_window):
        finish = max(start, ready, opens) + _MIN_STOP
        if finish <= min(end, cutoff, closes):
            return finish
    return None


def respect_trip_window(
    requirement: TravelRequirement,
    itinerary: list[ItineraryDay],
    *,
    annotate: bool = False,
) -> list[ItineraryDay]:
    """Keep the dated days and existing notes, without mutating a saved draft."""
    if not (requirement.arrival_time or requirement.departure_time):
        return itinerary

    result = itinerary
    for index, day in enumerate(itinerary):
        arrival = requirement.arrival_time if day.day == 1 else None
        departure = requirement.departure_time if day.day == requirement.days else None
        if not (arrival or departure):
            continue

        cursor = _minutes(arrival or "00:00")
        cutoff = _minutes(departure) - _DEPARTURE_BUFFER if departure else 24 * 60
        kept, removed = [], []
        for slot in day.slots:
            finish = _finish(slot, cursor, cutoff)
            if finish is None:
                removed.append(slot)
            else:
                kept.append(slot)
                cursor = finish
        if not (removed or annotate):
            continue

        notes = list(day.notes)
        if arrival:
            lost_morning = any(s.period == "morning" for s in removed) and not any(
                s.period == "morning" for s in kept
            )
            notes.append(
                f"抵达时间 {arrival}，已略去上午的安排。"
                if lost_morning
                else f"预计 {arrival} 抵达。"
            )
        if departure:
            if not kept:
                notes.append(f"请为 {departure} 出发预留交通时间。")
            elif removed:
                notes.append(
                    f"已为 {departure} 出发预留至少 30 分钟，请另行核对去车站或机场的路程。"
                )
            else:
                notes.append(
                    f"预计 {departure} 离开，至少留出 30 分钟机动时间，另请核对到车站或机场的路程。"
                )
        if removed:
            notes.append(
                f"已略过 {len(removed)} 项时间冲突的安排。"
                if kept
                else "当天只预留交通和休息时间。"
            )
            missed_keys = _places(removed) - _places(kept)
            missed = [name for name in requirement.must_visit if place_key(name) in missed_keys]
            if missed:
                notes.append(f"必去地点「{'、'.join(missed)}」未能排入当天，请调整时间或改日游览。")
        notes = list(dict.fromkeys(notes))
        if not removed and notes == day.notes:
            continue
        if result is itinerary:
            result = itinerary.copy()
        result[index] = day.model_copy(update={"slots": kept, "notes": notes})
    return result


def _places(slots: list[TimeSlot]) -> set[str]:
    return {place_key(name) for slot in slots for name in (slot.title, slot.location) if name}
