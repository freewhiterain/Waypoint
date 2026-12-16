"""Planner contract tests. Use real entry points with synthetic trips only."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.schemas.planning import TravelRequirement
from app.schemas.slots import SlotUpdate, TripSlots
from app.schemas.tools import TripFormResult
from app.services.slots import (
    InMemorySlotRepository,
    apply_slot_update,
    confirm_slots,
    load_slots,
    store_slots,
)
from app.services.trip_form import build_requirement

FORM = dict(destination="杭州", departure_date="2027-05-01", days=2)
CONTEXT = dict(
    adults=2,
    must_visit=["西湖"],
    avoid_places=["灵隐寺"],
    relaxed_days=[1, 2],
    arrival_time="10:00",
    departure_time="17:00",
    food_preferences=["不吃辣"],
    budget=2000,
)


def test_damaged_field_does_not_erase_good_context():
    req = build_requirement(FORM, {"requirement_context": dict(CONTEXT, budget=-1)})
    assert req.budget is None
    assert req.adults == 2 and req.must_visit == ["西湖"]
    assert build_requirement(FORM, {"requirement_context": "broken"}).destination == "杭州"


def test_changed_destination_discards_place_and_time_but_not_people():
    req = build_requirement(
        dict(FORM, destination="成都", days=1),
        {"initial_values": FORM, "requirement_context": CONTEXT},
    )
    assert not (req.must_visit or req.avoid_places or req.arrival_time or req.departure_time)
    assert (req.food_preferences, req.adults) == (["不吃辣"], 2)
    assert req.relaxed_days == []


def test_trim_day_reference_and_apply_individual_override():
    data = TripFormResult(**dict(FORM, days=1), details={"adults": 3, "budget": None})
    req = build_requirement(
        data.model_dump(), {"initial_values": FORM, "requirement_context": CONTEXT}
    )
    assert req.relaxed_days == [1]
    assert (req.adults, req.budget, req.departure_time) == (3, None, "17:00")


def test_time_window_survives_revisions():
    slots, _ = apply_slot_update(
        TripSlots(**FORM), SlotUpdate(), user_text="早上10点到杭州，下午5点离开"
    )
    assert slots.requirement_context()["arrival_time"] == "10:00"
    slots, _ = apply_slot_update(slots, SlotUpdate(), user_text="再加一个人")
    assert slots.requirement_context()["departure_time"] == "17:00"
    changed, _ = apply_slot_update(slots, SlotUpdate(destination="苏州"), user_text="改去苏州")
    assert changed.arrival_time is None and changed.departure_time is None


@pytest.mark.asyncio
async def test_form_only_saves_trip_scope():
    repo = InMemorySlotRepository()
    await store_slots(repo, "trip", TripSlots(**FORM, **CONTEXT))
    await confirm_slots(
        repo,
        "trip",
        {
            **FORM,
            "destination": "成都",
            "days": 1,
            "details": {"adults": 3, "arrival_time": "11:00"},
        },
    )
    slots = await load_slots(repo, "trip")
    assert (slots.adults, slots.arrival_time, slots.departure_time) == (3, "11:00", None)
    assert not (slots.relaxed_days or slots.must_visit or slots.avoid_places)


@pytest.mark.parametrize(
    "changes",
    [
        {"arrival_time": "9:00"},
        {"departure_time": "24:00"},
        {"adults": 0},
        {"children": -1},
        {"arrival_time": "17:00", "departure_time": "08:00"},
        {"budget": -1},
        {"budget": float("inf")},
        {"unexpected": 1},
        {"style": "随便编的值"},
        {"style": None},
    ],
)
def test_invalid_explicit_details_fail_before_planning(changes):
    with pytest.raises(ValidationError):
        TripFormResult(**dict(FORM, days=1), details=changes)


def test_defaults_are_user_scoped_and_reversible():
    from app.planning.intake import resolve_trip

    args = {"initial_values": FORM, "requirement_context": {"adults": 3}}
    saved = {
        "origin": "成都",
        "food_preferences": ["不吃辣"],
        "budget": 1500,
        "must_visit": ["武侯祠"],
    }
    resolved = resolve_trip(FORM, args, saved)
    assert (
        resolved.budget == 1500
        and resolved.food_preferences == ["不吃辣"]
        and not resolved.must_visit
    )
    explicit = resolve_trip({**FORM, "details": {"budget": None}}, args, saved)
    assert explicit.budget is None and explicit.origin == "成都"
    no_memory = resolve_trip({**FORM, "details": {"use_preferences": False}}, args, saved)
    assert not no_memory.food_preferences and no_memory.adults == 3 and not no_memory.origin
    assert resolve_trip(FORM, args, {}).budget is None
    assert resolve_trip(FORM, args, {"origin": "杭州"}).origin is None


def test_direct_route_and_form_apply_the_same_policy():
    from app.memory.defaults import apply_preference_defaults
    from app.planning.intake import resolve_trip

    prefs = {"styles": ["慢游"], "budget": 3300, "origin": "杭州", "food_preferences": ["清淡"]}
    form = dict(FORM, budget=1200, food_preferences=["素食"])
    assert resolve_trip(form, {}, prefs) == apply_preference_defaults(
        TravelRequirement(**form), prefs
    )
    assert resolve_trip(form, {}, prefs).food_preferences == ["素食"]


@pytest.mark.parametrize(
    ("choice", "expected", "rest"),
    [
        ("标准", ["标准", "美食", "博物馆"], []),
        ("特种兵", ["特种兵", "美食", "博物馆"], []),
        ("慢游", ["慢游", "美食", "博物馆"], [1, 2]),
        ("吃货", ["吃货", "节奏轻松", "博物馆"], [1, 2]),
        ("亲子", ["亲子", "节奏轻松", "美食", "博物馆"], [1, 2]),
    ],
)
@pytest.mark.asyncio
async def test_confirmed_style_is_applied_once_to_both_request_and_conversation(
    choice, expected, rest
):
    context = dict(CONTEXT, styles=["节奏轻松", "美食", "博物馆"])
    repo = InMemorySlotRepository()
    await store_slots(repo, "pace", TripSlots(**FORM, **context))
    form = TripFormResult(**FORM, details={"style": choice}).model_dump()
    assert form["details"] == {"style": choice}
    await confirm_slots(repo, "pace", form)
    slots = await load_slots(repo, "pace")
    req = build_requirement(form, {"initial_values": FORM, "requirement_context": context})
    assert slots.styles == req.styles == expected
    assert slots.relaxed_days == req.relaxed_days == rest
    assert slots.must_visit == req.must_visit == ["西湖"]


def test_new_pace_preserves_a_specific_rest_day_and_personal_interests():
    context = dict(styles=["慢节奏", "慢游摄影"], relaxed_days=[2])
    req = build_requirement(
        dict(FORM, details={"style": "特种兵"}), {"requirement_context": context}
    )
    assert req.styles == ["特种兵", "慢游摄影"]
    assert req.relaxed_days == [2]


@pytest.mark.asyncio
async def test_read_confirmed_prefs_only_and_honor_delete():
    from app.memory.service import InMemoryPreferenceRepository
    from app.planning.intake import resolve_for_user
    from app.schemas.governance import PreferenceRecord

    repo = InMemoryPreferenceRepository()
    now = datetime.now(UTC)
    await repo.upsert(
        PreferenceRecord(
            id="1", user_id="a", key="budget", value=3500, confirmed_at=now, updated_at=now
        )
    )
    assert (await resolve_for_user(FORM, {}, user_id="a", repository=repo)).budget == 3500
    assert (await resolve_for_user(FORM, {}, user_id="b", repository=repo)).budget is None
    await repo.delete("a", "budget")
    assert (await resolve_for_user(FORM, {}, user_id="a", repository=repo)).budget is None
