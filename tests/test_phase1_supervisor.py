import asyncio
from datetime import date

import pytest

from app.agents.itinerary.planner import schedule_by_rules
from app.agents.supervisor import run_travel_planning
from app.agents.subagents.registry import SubagentRegistry
from app.schemas.planning import CandidateOption, ResearchTask, TravelRequirement, WorkerResult
from app.schemas.research import SubagentResponse


def requirement():
    return TravelRequirement(
        origin="Shanghai",
        destination="Chengdu",
        departure_date=date(2026, 8, 1),
        days=5,
        adults=2,
        styles=["culture", "food"],
    )


@pytest.mark.asyncio
async def test_supervisor_returns_full_draft_without_fake_realtime_facts():
    draft = await run_travel_planning(requirement())

    assert len(draft.worker_results) == 5
    assert {result.worker for result in draft.worker_results} == {
        "attractions",
        "transport",
        "hotel",
        "food",
        "weather",
    }
    assert len(draft.itinerary) == 5
    assert [slot.period for slot in draft.itinerary[0].slots] == [
        "morning",
        "afternoon",
        "evening",
    ]
    assert "order" not in draft.model_dump_json().lower()
    assert "payment" not in draft.model_dump_json().lower()


def test_itinerary_reads_candidates_from_attractions_worker():
    attractions = WorkerResult(
        task_id="attractions-1",
        worker="attractions",
        status="completed",
        summary="ok",
        options=[CandidateOption(name="Wuhou Shrine", category="attractions")],
    )

    itinerary, _warnings = schedule_by_rules(requirement(), [attractions])

    assert itinerary[0].slots[0].title == "Wuhou Shrine"


@pytest.mark.asyncio
async def test_supervisor_hydrates_worker_options_from_transport_coordinates_before_planning(monkeypatch):
    from app.agents import supervisor
    from app.schemas.planning import Evidence
    from app.schemas.research import EvidenceBoundCandidate

    class Registry:
        async def run(self, task, _requirement, **_kwargs):
            if task.task_type == "attractions":
                return SubagentResponse(
                    task_id=task.id,
                    worker="attractions",
                    status="completed",
                    candidates=[EvidenceBoundCandidate(name="测试景点", id="sight-1", evidence_ids=["ev-sight"])],
                    evidence=[Evidence(id="ev-sight", content="测试景点", source="catalog")],
                )
            if task.task_type == "transport":
                return SubagentResponse(
                    task_id=task.id,
                    worker="transport",
                    status="completed",
                    resolved_coordinates={"sight-1": (30.67, 104.06)},
                )
            return SubagentResponse(task_id=task.id, worker=task.task_type, status="unavailable")

    seen = {}

    async def plan(_requirement, results, *, llm=None):
        option = next(option for result in results for option in result.options if option.id == "sight-1")
        seen.update(option.attributes)
        return [], []

    monkeypatch.setattr(supervisor, "plan_itinerary", plan)

    await run_travel_planning(requirement(), Registry())

    assert seen["latitude"] == 30.67
    assert seen["longitude"] == 104.06


@pytest.mark.asyncio
async def test_supervisor_geocodes_only_missing_itinerary_stops_when_external_tools_are_enabled(monkeypatch):
    from datetime import date
    from types import SimpleNamespace

    from app.agents import route_graph, supervisor
    from app.schemas.planning import ItineraryDay, TimeSlot

    selected = CandidateOption(id="selected", name="被选景点", category="attractions")
    unused = CandidateOption(id="unused", name="未选景点", category="attractions")
    result = WorkerResult(
        task_id="attractions",
        worker="attractions",
        status="completed",
        summary="places",
        options=[selected, unused],
    )
    seen = {}

    class FakeAmap:
        def __init__(self, *, store):
            pass

        async def resolve_coordinates(self, city, places):
            seen.update(city=city, names=[place.name for place in places])
            return {place.id: (30.67, 104.06) for place in places}

    monkeypatch.setattr(supervisor, "settings", SimpleNamespace(enable_external_tools=True, effective_amap_key="test"))
    monkeypatch.setattr(route_graph, "AmapRouteProvider", FakeAmap)
    monkeypatch.setattr(route_graph, "RouteGraphStore", lambda: None)

    await supervisor._geocode_itinerary_options(
        TravelRequirement(destination="成都", departure_date=date(2026, 12, 10), days=1),
        [result],
        [ItineraryDay(
            day=1,
            date=date(2026, 12, 10),
            slots=[TimeSlot(period="morning", title="被选景点")],
        )],
    )

    assert seen == {"city": "成都", "names": ["被选景点"]}
    assert selected.attributes == {"latitude": 30.67, "longitude": 104.06}
    assert unused.attributes == {}


class CountingWorker:
    def __init__(self):
        self.active = 0
        self.max_active = 0

    async def run(self, task: ResearchTask, requirement: TravelRequirement) -> SubagentResponse:
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        await asyncio.sleep(0.02)
        self.active -= 1
        return SubagentResponse(
            task_id=task.id,
            worker=task.task_type,
            status="completed",
            summary="ok",
        )


@pytest.mark.asyncio
async def test_supervisor_executes_independent_workers_in_parallel():
    worker = CountingWorker()
    registry = SubagentRegistry(
        {
            "attractions": worker,
            "transport": worker,
            "hotel": worker,
            "food": worker,
            "weather": worker,
        }
    )

    draft = await run_travel_planning(requirement(), registry)

    assert len(draft.worker_results) == 5
    assert worker.max_active >= 2
