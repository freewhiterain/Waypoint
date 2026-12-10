from datetime import date

import pytest

from app.schemas.planning import Evidence, ItineraryDay, TimeSlot, TravelPlanDraft, TravelRequirement, WorkerResult
from app.services.multi_city import run_multi_city_planning


def base_requirement():
    return TravelRequirement(destination="成都", departure_date=date(2026, 12, 20), days=1)


def draft(requirement):
    return TravelPlanDraft(
        requirement=requirement,
        itinerary=[
            ItineraryDay(
                day=index + 1,
                date=requirement.departure_date.fromordinal(requirement.departure_date.toordinal() + index),
                slots=[TimeSlot(period="morning", title=requirement.destination)],
                notes=[],
            )
            for index in range(requirement.days)
        ],
        worker_results=[WorkerResult(task_id="attractions-1", worker="attractions", status="completed", summary="景点资料")],
        evidence=[Evidence(id="e1", content=f"{requirement.destination} guide", source="test")],
    )


@pytest.mark.asyncio
async def test_multi_city_planning_advances_days_merges_and_tags_city_results():
    called = []

    async def runner(requirement):
        called.append(requirement)
        return draft(requirement)

    result = await run_multi_city_planning(
        [{"destination": "成都", "days": 2}, {"destination": "重庆", "days": 1}],
        date(2026, 12, 20),
        base_requirement(),
        runner=runner,
    )

    assert [req.departure_date for req in called] == [date(2026, 12, 20), date(2026, 12, 22)]
    assert called[1].origin == "成都"
    assert result.requirement.destination == "成都 → 重庆"
    assert result.requirement.days == 3
    assert [day.day for day in result.itinerary] == [1, 2, 3]
    assert result.itinerary[2].notes == ["跨城转场：从 成都 前往 重庆"]
    assert result.worker_results[1].summary == "[重庆] 景点资料"
    assert result.evidence[1].metadata["leg_city"] == "重庆"


@pytest.mark.asyncio
async def test_multi_city_rejects_invalid_leg_count_or_more_than_thirty_days():
    async def runner(requirement):
        return draft(requirement)

    with pytest.raises(ValueError, match="2 到 4"):
        await run_multi_city_planning([{"destination": "成都", "days": 1}], date(2026, 1, 1), base_requirement(), runner)
    with pytest.raises(ValueError, match="30"):
        await run_multi_city_planning(
            [{"destination": "成都", "days": 16}, {"destination": "重庆", "days": 15}],
            date(2026, 1, 1), base_requirement(), runner,
        )
