from datetime import date

import pytest

from app.agents.itinerary.planner import schedule_by_rules
from app.schemas.planning import TravelRequirement
from app.services.requirements import RequirementExtractor


def plan(days: int, **overrides):
    requirement = TravelRequirement(
        origin="杭州",
        destination="上海",
        departure_date=date(2026, 12, 20),
        days=days,
        **overrides,
    )
    itinerary, _ = schedule_by_rules(requirement, [])
    return itinerary


def periods(day):
    return {slot.period for slot in day.slots}


def test_one_day_late_arrival_and_early_departure_clip_daylight_slots():
    itinerary = plan(1, arrival_time="18:00", departure_time="10:00")

    assert len(itinerary) == 1
    assert periods(itinerary[0]) <= {"lunch"}
    assert any("抵达时间 18:00" in note for note in itinerary[0].notes)
    assert any("10:00 出发" in note for note in itinerary[0].notes)


def test_one_day_midday_arrival_keeps_afternoon_and_evening():
    itinerary = plan(1, arrival_time="13:00")

    assert "morning" not in periods(itinerary[0])
    assert "afternoon" in periods(itinerary[0])
    assert "evening" in periods(itinerary[0])
    assert any("已略去上午" in note for note in itinerary[0].notes)


def test_unrestricted_arrival_and_departure_still_add_notes():
    day = plan(1, arrival_time="09:00", departure_time="21:00")[0]

    assert "morning" in periods(day) and "evening" in periods(day)
    assert any("预计 09:00 抵达" in note for note in day.notes)
    assert any("预计 21:00 离开" in note for note in day.notes)


@pytest.mark.parametrize("cutoff", ["17:00", "18:00"])
def test_departure_before_dinner_does_not_keep_an_evening_stop(cutoff):
    last_day = plan(2, departure_time=cutoff)[-1]
    assert not periods(last_day).intersection({"evening", "night"})
    assert "morning" in periods(last_day)



def test_multi_day_windows_only_clip_first_and_last_day():
    itinerary = plan(3, arrival_time="17:30", departure_time="13:30")

    assert len(itinerary) == 3
    assert periods(itinerary[0]) <= {"evening", "night"}
    assert "morning" in periods(itinerary[1])
    assert periods(itinerary[2]) <= {"morning", "lunch"}
    assert any("13:30 出发" in note for note in itinerary[2].notes)


def test_multi_day_early_last_departure_drops_morning_attraction():
    itinerary = plan(2, departure_time="10:30")

    assert "morning" not in periods(itinerary[-1])
    assert not periods(itinerary[-1]) - {"lunch"}


@pytest.mark.asyncio
async def test_requirement_extractor_keeps_imported_arrival_and_return_times():
    result = await RequirementExtractor().extract(
        "从杭州出发去上海，2026-12-20出发，游玩3天，预计14:30抵达，返程09:50出发。",
        use_llm=False,
    )

    assert result.arrival_time == "14:30"
    assert result.departure_time == "09:50"


@pytest.mark.parametrize("value", ["7:30", "24:00", "12:60", "noon"])
def test_time_fields_require_zero_padded_hh_mm(value):
    with pytest.raises(ValueError):
        TravelRequirement(
            destination="上海", departure_date=date(2026, 12, 20), days=1, arrival_time=value
        )
