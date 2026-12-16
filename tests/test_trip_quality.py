"""Black-box contracts for the user-facing final itinerary review."""

from datetime import date, timedelta

import pytest

from app.schemas.planning import (
    CandidateOption,
    Evidence,
    ItineraryDay,
    TimeSlot,
    TravelPlanDraft,
    TravelRequirement,
    WorkerResult,
)
from app.services.trip_quality import review_plan

START = date(2027, 6, 2)


def _visit(title, period="morning", cost=0, **kwargs):
    return TimeSlot(period=period, title=title, estimated_cost=cost, **kwargs)


def _plan(*slots, evidence=(), workers=(), **constraints):
    req = TravelRequirement(
        destination="杭州", departure_date=START, **({"days": 1, "adults": 2} | constraints)
    )
    return TravelPlanDraft(
        requirement=req,
        itinerary=[ItineraryDay(day=1, date=START, slots=list(slots))],
        evidence=list(evidence),
        worker_results=list(workers),
    )


def _source(title):
    return Evidence(source="景区公告", content=f"{title}开放时间为 09:00–20:00。")


def test_named_stops_and_known_costs_do_not_trigger_false_warnings():
    plan = _plan(
        _visit("西湖风景名胜区"),
        _visit("自由活动", "afternoon", None),
        _visit("雷峰塔", "late_afternoon", 40, travel_minutes=12),
        _visit("自由安排晚餐", "evening", None),
        must_visit=["杭州西湖", "雷峰塔"],
        budget=80,
        evidence=[_source("西湖风景名胜区"), _source("雷峰塔")],
    )
    assert review_plan(plan) == []


def test_worker_evidence_supports_a_named_stop_when_indexes_are_empty():
    source = Evidence(id="p3", source="本地景点目录", content="全年免费开放")
    option = CandidateOption(name="西湖", category="attractions", evidence_ids=["p3"])
    worker = WorkerResult(
        task_id="sights",
        worker="attractions",
        status="completed",
        summary="景点",
        options=[option],
        evidence=[source],
    )
    assert review_plan(_plan(_visit("西湖"), workers=[worker])) == []


def test_unrelated_or_broken_citations_do_not_support_named_stops():
    plan = _plan(
        _visit("西湖", evidence_indexes=[-1, 0, 99]),
        _visit("雷峰塔", "afternoon", travel_minutes=12),
        _visit("西湖", "night", travel_minutes=20),
        evidence=[_source("灵隐寺")],
    )
    warnings = review_plan(plan)
    assert len(warnings) == 1
    assert "依据" in warnings[0]
    assert warnings[0].count("西湖") == 1
    assert "雷峰塔" in warnings[0]


def test_sight_name_inside_an_unrelated_source_is_not_an_attestation():
    plan = _plan(_visit("西湖"), evidence=[_source("西湖文化广场")])
    assert "依据" in " ".join(review_plan(plan))
    plan.evidence = [_source("杭州西湖风景名胜区")]
    assert review_plan(plan) == []


def test_structured_catalog_names_allow_visit_when_name_missing_from_text():
    source = Evidence(source="景点目录", content="免费入园", metadata={"name": "杭州西湖"})
    plan = _plan(_visit("西湖风景名胜区"), evidence=[source])
    assert review_plan(plan) == []


def test_explicitly_named_place_is_checked_for_restaurant_visits():
    plan = _plan(
        _visit("知味观", "evening", 12),
        must_visit=["知味观"],
        avoid_places=["灵隐寺"],
        budget=100,
    )
    assert review_plan(plan) == []


def test_evidence_and_requirements_use_catalog_landmark_aliases():
    plan = _plan(
        _visit("西溪国家湿地公园"),
        must_visit=["西溪湿地"],
        evidence=[_source("西溪湿地公园")],
    )
    assert review_plan(plan) == []


def test_aliases_do_not_repeat_the_same_missing_visit_or_blocked_visit():
    plan = _plan(
        _visit("西湖风景名胜区"),
        must_visit=["西溪湿地", "西溪湿地公园"],
        avoid_places=["西湖", "杭州西湖风景名胜区"],
        evidence=[_source("西湖")],
    )
    warnings = review_plan(plan)
    assert len(warnings) == 2
    assert all("、" not in warning for warning in warnings)


def test_matching_is_about_the_actual_stop_not_an_address_or_nearby_restaurant():
    plan = _plan(
        _visit("西湖文化广场", location="杭州市西湖区"),
        _visit("西湖醋鱼餐厅", "evening", travel_minutes=8),
        must_visit=["西湖", "西湖", "  "],
        avoid_places=["西湖", "西湖文化广场"],
        evidence=[_source("西湖文化广场")],
    )
    old = plan.model_dump()
    warnings = review_plan(plan)
    assert len(warnings) == 2
    assert any("必去" in s and s.count("西湖") == 1 for s in warnings)
    assert any("避开" in s and "西湖文化广场" in s and s.count("西湖") == 1 for s in warnings)
    assert old == plan.model_dump()
    plan.warnings += warnings
    assert review_plan(plan) == []


@pytest.mark.parametrize("second_day, offset", [(2, 2), (1, 1), (3, 1)])
def test_wrong_date_or_day_number(second_day, offset):
    plan = _plan(_visit("自由活动"), days=2)
    plan.itinerary.append(
        ItineraryDay(day=second_day, date=START + timedelta(days=offset), slots=[])
    )
    warnings = review_plan(plan)
    assert len(warnings) == 1 and "日期" in warnings[0]


def test_missing_day_but_not_empty_day():
    plan = _plan(days=2)
    assert "日期" in " ".join(review_plan(plan))
    plan.itinerary.append(ItineraryDay(day=2, date=START + timedelta(days=1), slots=[]))
    assert review_plan(plan) == []


def test_no_route_duration_warns_once_only_between_distinct_stops():
    plan = _plan(
        _visit("西湖"),
        _visit("西湖", "afternoon"),
        _visit("雷峰塔", "late_afternoon"),
        _visit("知味观", "evening"),
        evidence=[_source("西湖"), _source("雷峰塔")],
    )
    warnings = review_plan(plan)
    assert len(warnings) == 1 and "路程" in warnings[0] and "第 1 天" in warnings[0]
    for slot in plan.itinerary[0].slots[2:]:
        slot.travel_minutes = 0
    assert review_plan(plan) == []


def test_budget_uses_full_party_and_unknown_prices_never_count_as_free():
    plan = _plan(
        _visit("雷峰塔", cost=40),
        _visit("晚餐", "evening", None, travel_minutes=10),
        budget=79,
        evidence=[_source("雷峰塔")],
    )
    warnings = review_plan(plan)
    assert len(warnings) == 1 and "80" in warnings[0] and "超" in warnings[0]
    plan.requirement.budget = 200
    warnings = review_plan(plan)
    assert len(warnings) == 1 and "价格" in warnings[0]
    plan.requirement.budget = None
    assert review_plan(plan) == []


def test_missing_hotel_price_for_an_overnight_stay():
    plan = _plan(_visit("自由活动"), days=2, budget=500)
    plan.itinerary.append(ItineraryDay(day=2, date=START + timedelta(days=1), slots=[]))
    assert "住宿" in " ".join(review_plan(plan))
