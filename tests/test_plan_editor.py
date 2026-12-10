from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_current_user
from app.main import app
from app.models.base import get_db
from app.agents.trip_cost import estimate_trip_cost, hotel_price
from app.schemas.planning import CandidateOption, Evidence, ItineraryDay, TimeSlot, TravelPlanDraft, TravelRequirement, WorkerResult
from app.services.plan_editor import generate_variant_plan, mutate_plan


def _option(option_id, name, worker, cost=0, lat=31.2304, lng=121.4737, **attributes):
    return CandidateOption(
        id=option_id,
        name=name,
        category=worker,
        description=f"{name}介绍",
        estimated_cost=cost,
        attributes={"latitude": lat, "longitude": lng, **attributes},
        evidence_ids=["e1"],
    )


def make_plan():
    attractions = [
        _option("park", "滨江公园", "attractions", 50, type="公园", opening_hours="06:00-22:00"),
        _option("garden", "古典园林", "attractions", 40, lat=31.231, type="园林", opening_hours="08:00-18:00"),
        _option("museum", "城市博物馆", "attractions", 20, lat=31.232, type="博物馆", opening_hours="09:00-18:00"),
        _option("museum2", "艺术馆", "attractions", 10, lat=31.233, type="美术馆", opening_hours="09:00-18:00"),
        _option("cheap_sight", "免费展馆", "attractions", 0, lat=31.234, type="博物馆", opening_hours="09:00-18:00"),
        _option("science", "科学馆", "attractions", 15, lat=31.2305, type="科技馆", opening_hours="09:00-18:00"),
    ]
    food = [
        _option("meal_high", "高价餐厅", "food", 200, lat=31.2305, opening_hours="10:00-22:00"),
        _option("meal_low", "平价餐厅", "food", 30, lat=31.2306, opening_hours="10:00-22:00"),
        _option("meal_low2", "平价小馆", "food", 25, lat=31.2307, opening_hours="10:00-22:00"),
        _option("meal_low3", "社区食堂", "food", 20, lat=31.2308, opening_hours="10:00-22:00"),
    ]
    hotels = [
        _option("hotel_high", "高价酒店", "hotel", 500, lat=31.2303),
        _option("hotel_low", "平价酒店", "hotel", 100, lat=31.2302),
    ]
    results = [
        WorkerResult(task_id="attractions", worker="attractions", status="completed", summary="", options=attractions),
        WorkerResult(task_id="food", worker="food", status="completed", summary="", options=food),
        WorkerResult(task_id="hotels", worker="hotel", status="completed", summary="", options=hotels),
    ]
    return TravelPlanDraft(
        requirement=TravelRequirement(destination="上海", departure_date=date(2026, 12, 20), days=2, budget=1000),
        itinerary=[
            ItineraryDay(
                day=1,
                date=date(2026, 12, 20),
                notes=["住宿：高价酒店。旧住宿说明", "天气：晴"],
                slots=[
                    TimeSlot(period="morning", title="滨江公园", estimated_cost=50, evidence_indexes=[0]),
                    TimeSlot(period="lunch", title="高价餐厅", estimated_cost=200, evidence_indexes=[0]),
                    TimeSlot(period="afternoon", title="古典园林", estimated_cost=40, evidence_indexes=[0]),
                    TimeSlot(period="evening", title="高价餐厅", estimated_cost=200, evidence_indexes=[0]),
                ],
            ),
            ItineraryDay(
                day=2,
                date=date(2026, 12, 21),
                notes=["第二天备注"],
                slots=[
                    TimeSlot(period="morning", title="城市博物馆", estimated_cost=20, evidence_indexes=[0]),
                    TimeSlot(period="afternoon", title="艺术馆", estimated_cost=10, evidence_indexes=[0]),
                    TimeSlot(period="evening", title="平价餐厅", estimated_cost=30, evidence_indexes=[0]),
                ],
            ),
        ],
        worker_results=results,
        evidence=[Evidence(id="e1", content="城市地点信息", source="测试")],
    )


def test_swap_days_moves_content_and_notes_without_reordering_dates():
    plan = make_plan()

    updated = mutate_plan(plan, "swap_days", {"day_a": 1, "day_b": 2})

    assert [(day.day, day.date.isoformat()) for day in updated.itinerary] == [(1, "2026-12-20"), (2, "2026-12-21")]
    assert updated.itinerary[0].slots[0].title == "城市博物馆"
    assert updated.itinerary[0].notes == ["住宿：高价酒店。旧住宿说明", "第二天备注"]
    assert updated.itinerary[1].slots[0].title == "滨江公园"
    assert updated.itinerary[1].notes == ["天气：晴"]
    assert plan.itinerary[0].slots[0].title == "滨江公园"


def test_replace_slot_updates_candidate_details_evidence_and_travel():
    plan = make_plan()

    updated = mutate_plan(plan, "replace_slot", {"day": 1, "slot_index": 0, "option_id": "science"})
    slot = updated.itinerary[0].slots[0]

    assert (slot.title, slot.description, slot.estimated_cost, slot.opening_window) == (
        "科学馆", "科学馆介绍", 15, "09:00-18:00"
    )
    assert slot.evidence_indexes == [0]
    assert slot.travel_minutes is not None
    assert slot.travel_mode in {"walk", "drive"}
    assert plan.itinerary[0].slots[0].title == "滨江公园"


def test_replace_slot_requires_an_unused_candidate():
    with pytest.raises(ValueError, match="already in the itinerary"):
        mutate_plan(make_plan(), "replace_slot", {"day": 1, "slot_index": 0, "option_id": "garden"})


def test_remove_slot_respects_pins_and_recalculates_following_leg():
    plan = make_plan()

    with pytest.raises(ValueError, match="is pinned"):
        mutate_plan(plan, "remove_slot", {"day": 1, "slot_index": 0, "pinned_titles": ["滨江公园"]})

    updated = mutate_plan(plan, "remove_slot", {"day": 1, "slot_index": 0})
    assert [slot.title for slot in updated.itinerary[0].slots] == ["高价餐厅", "古典园林", "高价餐厅"]
    assert updated.itinerary[0].slots[0].travel_minutes is not None


def test_plan_b_indoor_replaces_outdoor_slots_but_leaves_pinned_places():
    plan = make_plan()

    updated = mutate_plan(plan, "plan_b_indoor", {"day": 1, "pinned_titles": ["古典园林"]})

    assert updated.itinerary[0].slots[0].title in {"免费展馆", "科学馆"}
    assert updated.itinerary[0].slots[2].title == "古典园林"


def test_plan_b_halfday_removes_unpinned_morning_and_keeps_other_periods():
    plan = make_plan()

    updated = mutate_plan(plan, "plan_b_halfday", {"day": 1, "pinned_titles": ["滨江公园"]})
    assert [slot.period for slot in updated.itinerary[0].slots] == ["morning", "lunch", "afternoon", "evening"]

    updated = mutate_plan(plan, "plan_b_halfday", {"day": 1})
    assert [slot.period for slot in updated.itinerary[0].slots] == ["lunch", "afternoon", "evening"]


def test_add_custom_stop_adds_a_mappable_option_and_inserts_by_period():
    plan = make_plan()

    updated = mutate_plan(plan, "add_custom_stop", {
        "day": 1,
        "period": "afternoon",
        "name": "滨江咖啡馆",
        "description": "河边休息点",
        "address": "滨江大道 10 号",
        "latitude": 31.2308,
        "longitude": 121.4739,
        "estimated_cost": 15,
        "worker": "food",
        "category": "咖啡店",
    })

    day = updated.itinerary[0]
    assert [slot.title for slot in day.slots] == ["滨江公园", "高价餐厅", "古典园林", "滨江咖啡馆", "高价餐厅"]
    option = next(option for result in updated.worker_results for option in result.options if option.name == "滨江咖啡馆")
    assert option.attributes["latitude"] == 31.2308
    assert option.attributes["address"] == "滨江大道 10 号"
    assert day.slots[3].travel_minutes is not None
    assert all(option.name != "滨江咖啡馆" for result in plan.worker_results for option in result.options)


def test_budget_variant_uses_cheaper_hotel_and_food_without_increasing_cost():
    plan = make_plan()
    before = estimate_trip_cost(plan.requirement, plan.itinerary, hotel_price(plan.itinerary, plan.worker_results)).total

    variant = generate_variant_plan(plan, "budget")
    after = estimate_trip_cost(variant.requirement, variant.itinerary, hotel_price(variant.itinerary, variant.worker_results)).total

    assert after < before
    assert variant.itinerary[0].notes[0].startswith("住宿：平价酒店")
    assert all(slot.title != "高价餐厅" for day in variant.itinerary for slot in day.slots)
    assert plan.itinerary[0].notes[0].startswith("住宿：高价酒店")


def test_relaxed_variant_keeps_at_most_one_attraction_per_day():
    variant = generate_variant_plan(make_plan(), "relaxed")

    attraction_names = {option.name for result in variant.worker_results if result.worker == "attractions" for option in result.options}
    assert [sum(slot.title in attraction_names for slot in day.slots) for day in variant.itinerary] == [1, 1]
    assert all(slot.travel_minutes is None or slot.travel_minutes >= 0 for day in variant.itinerary for slot in day.slots)


def test_unknown_mutation_and_variant_modes_fail_clearly():
    with pytest.raises(ValueError, match="unsupported"):
        mutate_plan(make_plan(), "do_something", {})
    with pytest.raises(ValueError, match="mode must"):
        generate_variant_plan(make_plan(), "busy")  # type: ignore[arg-type]


def test_draft_mutation_and_variant_routes_require_authentication(monkeypatch):
    plan = make_plan()
    client = TestClient(app)
    unauthenticated = client.post("/api/v1/drafts/variant", json={"plan": plan.model_dump(mode="json"), "mode": "relaxed"})
    assert unauthenticated.status_code == 401

    async def fake_db():
        yield object()

    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: SimpleNamespace(id=uuid4()))
    monkeypatch.setitem(app.dependency_overrides, get_db, fake_db)
    mutation = client.post("/api/v1/drafts/mutate", json={
        "plan": plan.model_dump(mode="json"),
        "action": "remove_slot",
        "payload": {"day": 1, "slot_index": 0},
    })
    variant = client.post("/api/v1/drafts/variant", json={"plan": plan.model_dump(mode="json"), "mode": "relaxed"})

    assert mutation.status_code == 200
    assert mutation.json()["itinerary"][0]["slots"][0]["title"] == "高价餐厅"
    assert variant.status_code == 200
    assert variant.json()["label"] == "轻松版"
