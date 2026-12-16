from datetime import date

import pytest

from app.agents.planner import create_research_plan, parallel_groups
from app.schemas.planning import TravelRequirement


@pytest.mark.parametrize(
    ("days", "leave", "include_hotel"),
    [
        (1, "17:00", False),
        (1, "23:45", False),
        (2, "17:00", True),
        (1, None, True),  # An open-ended day might be one leg of a longer itinerary.
    ],
)
def test_route_only_depends_on_places_needed_for_this_trip(days, leave, include_hotel):
    req = TravelRequirement(
        destination="成都",
        departure_date=date(2027, 5, 1),
        days=days,
        arrival_time="09:00",
        departure_time=leave,
        accommodation_preferences=["民宿"],
    )
    tasks = create_research_plan(req)
    places = {"attractions", "food"}
    if include_hotel:
        places.add("hotel")
    route = next(t for t in tasks if t.task_type == "transport")
    assert [set(t.task_type for t in row) for row in parallel_groups(tasks)] == [
        places,
        {"transport", "weather"},
    ]
    assert set(route.dependencies) == {t.id for t in tasks if t.task_type in places}
    assert ("住宿" in route.query) == include_hotel
    assert all(t.completion_criteria and t.required_tools for t in tasks)
