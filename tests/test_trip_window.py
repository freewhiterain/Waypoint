from datetime import date, timedelta

import pytest

from app.schemas.planning import ItineraryDay, TimeSlot, TravelRequirement
from app.services.trip_window import respect_trip_window

START = date(2031, 1, 10)


def trip(days=1, **values):
    return TravelRequirement(destination="杭州", departure_date=START, days=days, **values)


def day(number, *slots):
    return ItineraryDay(
        day=number, date=START + timedelta(days=number - 1), slots=list(slots), notes=["原备注"]
    )


def stop(period, title="西湖", **kwargs):
    return TimeSlot(period=period, title=title, **kwargs)


def test_hangzhou_last_day_dinner_after_departure_is_excluded():
    req = trip(days=2, arrival_time="10:00", departure_time="17:00", must_visit=["西湖"])
    first = day(1, stop("morning", travel_minutes=22), stop("evening", "晚餐"))
    last = day(
        2,
        stop("morning", "雷峰塔"),
        stop("afternoon", "自由活动"),
        stop("evening", "茶人村", estimated_cost=138),
    )
    original = [first, last]
    result = respect_trip_window(req, original)
    assert result[0] is first
    assert result[1].slots == last.slots[:2]
    assert result[1].notes[0] == "原备注"
    assert "17:00" in " ".join(result[1].notes)
    assert len(last.slots) == 3 and last.notes == ["原备注"]
    assert respect_trip_window(req, result) == result


def test_late_arrival_and_early_departure_keep_day_shells_and_unconstrained_days():
    req = trip(days=3, arrival_time="18:00", departure_time="09:00", must_visit=["西湖"])
    stops = [
        stop("morning", "西湖风景名胜区"),
        stop("lunch", "午餐"),
        stop("afternoon", "游船"),
        stop("late_afternoon", "下午茶"),
        stop("evening", "晚餐"),
        stop("night", "夜景"),
    ]
    middle = day(2, stop("morning", "博物馆"), stop("night", "赏月"))
    first, second, last = respect_trip_window(req, [day(1, *stops), middle, day(3, *stops)])
    assert first.slots == stops[-2:]
    assert "18:00" in " ".join(first.notes)
    assert any("必去" in note and "西湖" in note for note in first.notes)
    assert second is middle
    assert last.day == 3 and not last.slots and "09:00" in " ".join(last.notes)


def test_single_day_intersects_arrival_departure_and_opening_hours():
    req = trip(arrival_time="12:00", departure_time="16:00")
    lunch = stop("lunch", "午餐", opening_window="11:00-13:00")
    closed = stop("afternoon", "展馆", opening_window="17:00–21:00")
    open_air = stop("afternoon", "湖边散步", opening_window="全天")
    plan = [day(1, stop("morning"), lunch, closed, open_air, stop("late_afternoon"))]
    [result] = respect_trip_window(req, plan)
    assert result.slots == [lunch, open_air]
    assert all(t in " ".join(result.notes) for t in ("12:00", "16:00"))


def test_time_anchors_appear_once_and_aliases_match_in_missed_stop_notes():
    req = trip(departure_time="17:00", must_visit=["上海迪士尼乐园"])
    original = [day(1, stop("morning", "外滩"), stop("evening", "上海迪士尼度假区"))]
    result = respect_trip_window(req, original, annotate=True)
    notes = "".join(result[0].notes)
    assert notes.count("17:00") == 1 and "上海迪士尼乐园" in notes
    assert respect_trip_window(req, result) == result


@pytest.mark.parametrize(
    "arrival, departure", [("15:00", "13:00"), ("10:00", "10:00"), ("10:15", "11:00")]
)
def test_no_valid_time_for_transfer_and_stop(arrival, departure):
    req = trip(arrival_time=arrival, departure_time=departure)
    [result] = respect_trip_window(req, [day(1, stop("morning", travel_minutes=35))])
    assert not result.slots


def test_overnight_opening_and_non_boundary_days_unchanged():
    original = [day(1, stop("night", opening_window="18:00-01:00"))]
    for req in (trip(), trip(days=2, departure_time="09:00"), trip(arrival_time="19:00")):
        assert respect_trip_window(req, original) is original


def test_known_transfer_can_make_a_later_stop_impossible_without_losing_the_first():
    lunch = stop("lunch", "午餐")
    museum = stop("afternoon", "博物馆", travel_minutes=45)
    req = trip(arrival_time="12:00", departure_time="13:30")
    [result] = respect_trip_window(req, [day(1, lunch, museum)])
    assert result.slots == [lunch]
