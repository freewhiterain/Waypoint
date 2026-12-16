from datetime import date

from app.planning.output import finalize_plan
from app.schemas.planning import ItineraryDay, TimeSlot, TravelPlanDraft, TravelRequirement


def test_edit_recalculates_cost_after_time_pruning_without_rewriting_source_warnings():
    start = date(2027, 8, 12)
    req = TravelRequirement(
        destination="杭州",
        departure_date=start,
        days=1,
        budget=120,
        departure_time="17:00",
        adults=2,
    )
    lunch = TimeSlot(period="lunch", title="午餐", estimated_cost=100)
    dinner = TimeSlot(period="evening", title="晚餐", estimated_cost=300)
    day = ItineraryDay(day=1, date=start, slots=[lunch, dinner])
    original = TravelPlanDraft(
        requirement=req,
        itinerary=[day],
        worker_results=[],
        evidence=[],
        warnings=["票价来自历史快照"],
    )
    published = finalize_plan(original)
    assert published.itinerary[0].slots == [lunch]
    assert any("超过" in note and "200" in note for note in published.review_notes)
    assert published.warnings == original.warnings
    assert len(original.itinerary[0].slots) == 2
    assert finalize_plan(published) == published
    edited = published.model_copy(update={"requirement": req.model_copy(update={"budget": 999})})
    assert not any("超过" in note for note in finalize_plan(edited).review_notes)
