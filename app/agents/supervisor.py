"""Supervisor + Planner-Worker 的旅行规划主流程。

图结构（确定性 DAG）：
    planner → dispatch ⇄ run_worker（按依赖分组扇出，组内并行）
            → route_planner → synthesize → END

只有 synthesize 节点使用 LLM（可用时），其余全部是确定性函数。
"""

from __future__ import annotations

from app.planning.output import finalize_plan
import asyncio
import re
from typing import Annotated, Any, Literal, TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from pydantic import BaseModel, Field

from app.agents.planner import create_research_plan, parallel_groups
from app.agents.itinerary.planner import plan_itinerary, schedule_by_rules
from app.agents.itinerary.rules import TRANSPORT_NOTE_PREFIX
from app.agents.subagents.registry import create_default_subagent_registry
from app.config import settings
from app.governance.evidence import EvidenceGovernanceService, ReviewedResearch
from app.governance.events import TaskEventService
from app.rag.evidence import evidence_is_mock
from app.schemas.planning import (
    CandidateOption,
    ItineraryDay,
    ResearchTask,
    TimeSlot,
    TravelPlanDraft,
    TravelRequirement,
    WorkerResult,
)
from app.schemas.research import EvidenceBoundCandidate, SubagentResponse
from app.utils.callables import supported_kwargs
from app.utils.logger import app_logger


def _worker_result_mapping(value: Any) -> dict[str, dict[str, Any]]:
    if not value:
        return {}
    if isinstance(value, list):
        mapped: dict[str, dict[str, Any]] = {}
        for item in value:
            data = item.model_dump(mode="json") if hasattr(item, "model_dump") else dict(item)
            task_id = data.get("task_id")
            if task_id:
                mapped[task_id] = data
        return mapped
    if isinstance(value, dict) and "task_id" in value and "worker" in value:
        return {str(value["task_id"]): dict(value)}
    return {str(task_id): (payload.model_dump(mode="json") if hasattr(payload, "model_dump") else dict(payload)) for task_id, payload in dict(value).items()}


def merge_worker_results(current: Any, incoming: Any) -> dict[str, dict[str, Any]]:
    """LangGraph reducer that deterministically merges worker results by task id."""
    merged = _worker_result_mapping(current)
    merged.update(_worker_result_mapping(incoming))
    return merged


class SupervisorState(TypedDict, total=False):
    requirement: dict[str, Any]
    tasks: list[dict[str, Any]]
    groups: list[list[str]]
    group_index: int
    task: dict[str, Any]
    worker_results: Annotated[dict[str, dict[str, Any]], merge_worker_results]
    subagent_responses: Annotated[dict[str, dict[str, Any]], merge_worker_results]
    itinerary: list[dict[str, Any]]
    draft: dict[str, Any]
    status: str
    warnings: list[str]
    task_id: str
    user_id: str
    conversation_id: str | None


def _candidate_to_option(candidate: EvidenceBoundCandidate, worker: str) -> CandidateOption:
    return CandidateOption(
        id=candidate.id or uuid4().hex,
        name=candidate.name,
        category=candidate.category or worker,
        description=candidate.description,
        estimated_cost=candidate.estimated_cost,
        attributes=dict(candidate.attributes),
        evidence_ids=candidate.evidence_ids,
    )


def _subagent_response_to_worker_result(
    response: SubagentResponse,
    governance: EvidenceGovernanceService | None = None,
    *,
    is_mock: bool = False,
) -> WorkerResult:
    reviewed = (governance or EvidenceGovernanceService()).review([response])
    summary = _governed_summary(response, reviewed)
    return WorkerResult(
        task_id=response.task_id,
        worker=response.worker,
        status=response.status,
        summary=summary,
        options=[_candidate_to_option(candidate, response.worker) for candidate in reviewed.candidates],
        evidence=reviewed.evidence,
        warnings=reviewed.warnings,
        is_mock=is_mock,
    )


def _reviewed_response_to_worker_result(
    response: SubagentResponse,
    *,
    is_mock: bool = False,
) -> WorkerResult:
    reviewed = ReviewedResearch(
        claims=response.claims,
        candidates=response.candidates,
        evidence=response.evidence,
        warnings=response.warnings,
    )
    return WorkerResult(
        task_id=response.task_id,
        worker=response.worker,
        status=response.status,
        summary=_governed_summary(response, reviewed),
        options=[_candidate_to_option(candidate, response.worker) for candidate in response.candidates],
        evidence=response.evidence,
        warnings=response.warnings,
        is_mock=is_mock,
    )


def _governed_summary(response: SubagentResponse, reviewed) -> str:
    if response.status == "failed":
        return "Domain subagent execution failed."
    if reviewed.claims:
        return " ".join(claim.text for claim in reviewed.claims)
    if reviewed.candidates:
        candidate_count = len(reviewed.candidates)
        return f"已核验 {candidate_count} 个候选"
    if reviewed.evidence:
        evidence_count = len(reviewed.evidence)
        return f"保留 {evidence_count} 条证据，未保留有证据支持的结论"
    return "未保留有证据支持的结论"


def _coerce_subagent_response(result: Any) -> SubagentResponse:
    return result if isinstance(result, SubagentResponse) else SubagentResponse.model_validate(result)


def _worker_results_from_state(state: SupervisorState) -> list[WorkerResult]:
    values = _worker_result_mapping(state.get("worker_results", {})).values()
    return [WorkerResult.model_validate(value) for value in values]


def _subagent_responses_from_state(state: SupervisorState) -> list[SubagentResponse]:
    response_values = _worker_result_mapping(state.get("subagent_responses", {}))
    return [SubagentResponse.model_validate(value) for value in response_values.values()]


class _SlotText(BaseModel):
    period: Literal["morning", "lunch", "afternoon", "late_afternoon", "evening", "night"]
    description: str = Field(description="这个时段的一两句描述")


class _DayText(BaseModel):
    day: int
    slots: list[_SlotText] = Field(default_factory=list)


class _LLMItinerary(BaseModel):
    """成文阶段模型只输出每个时段的描述。

    原先要求模型把整份行程（日期、标题、耗时、营业时间、价格、备注）原样再输出
    一遍，而这些字段最后都以模板为准；输出越长，DeepSeek 越容易生成不合法的
    工具调用 JSON，整轮成文就退回模板。
    """

    days: list[_DayText] = Field(default_factory=list)


# 成文时给模型看的候选名单长度：要盖住地点库的候选数，否则模型会把排进行程的地点
# 说成"未在研究结果中出现"。交通段数量多、名称长，不需要全给。
_DIGEST_OPTIONS = 30
# 工具调用 JSON 偶尔不合法（OutputParserException），重试一次再退回模板。
_SYNTHESIS_ATTEMPTS = 2


async def synthesize_itinerary_with_llm(
    requirement: TravelRequirement,
    results: list[WorkerResult],
    template: list[ItineraryDay],
) -> list[ItineraryDay]:
    """用 LLM 基于 Worker 证据润色行程；失败或无 Key 时退回模板。"""
    if not settings.effective_llm_key:
        return template
    try:
        from app.core.llm import get_llm

        evidence_digest = "\n".join(
            f"[{result.worker}] {result.summary} "
            + "；".join(option.name for option in result.options[:_DIGEST_OPTIONS])
            + ("；证据：" + "；".join(item.content[:120] for item in result.evidence[:3]) if result.evidence else "")
            for result in results
        )
        structured = get_llm(temperature=0.3).with_structured_output(_LLMItinerary)
        system = (
            "你是行程编排专家，以 JSON 格式输出。只能使用给定研究结果中出现过的景点、餐厅和事实，"
            "不得虚构任何班次、价格、营业时间或天气结论；"
            "没有依据的信息直接不写，不要用“需实时确认”“以实际为准”这类话凑数，"
            "行程末尾已经有统一的提示。"
            "模板中每个时段的地点和先后顺序已按交通耗时排好，你只为每个时段写描述，"
            "按模板的时段顺序逐一返回，period 与模板一致，不要增删时段。"
            "travel_minutes 是交通耗时（有路线数据时是实测，没有时按两地直线距离估算）："
            "第一个时段是从住处出发，其余时段是从前一个时段的地点过来，"
            "travel_mode=walk 写成“步行约 X 分钟”，drive 写成“约 X 分钟车程”；"
            "为空的不要自己估算，也不要提交通；也不要写饭后回酒店之类模板里没有的路程。"
        )

        async def write_day(day: ItineraryDay) -> ItineraryDay:
            """一天一次调用、几天并行：比整份行程一次写完快，某天写坏了也只有那天退回模板。"""
            messages = [
                {"role": "system", "content": system},
                {
                    "role": "user",
                    "content": (
                        f"需求：{requirement.model_dump_json()}\n"
                        f"研究结果：\n{evidence_digest}\n"
                        f"这是第 {day.day} 天（共 {len(template)} 天）的模板：{day.model_dump_json()}\n"
                        "请用研究结果为模板里每个时段写描述，只返回这一天。"
                    ),
                },
            ]
            for attempt in range(_SYNTHESIS_ATTEMPTS):
                try:
                    response = _LLMItinerary.model_validate(await structured.ainvoke(messages))
                    break
                except Exception as exc:
                    if attempt + 1 == _SYNTHESIS_ATTEMPTS:
                        app_logger.warning(f"第{day.day}天成文失败，这一天用模板: {type(exc).__name__}")
                        return day
                    app_logger.warning(f"第{day.day}天成文第 {attempt + 1} 次未返回有效结果，重试: {type(exc).__name__}")
            if len(response.days) != 1:
                app_logger.warning(f"第{day.day}天成文返回了 {len(response.days)} 天，这一天用模板")
                return day
            return _merge_day(response.days[0], day)

        return list(await asyncio.gather(*(write_day(day) for day in template)))
    except Exception as exc:
        app_logger.warning(
            f"LLM itinerary synthesis failed; using deterministic template: llm_synthesis_failed "
            f"({type(exc).__name__})"
        )
        return template


def _merge_day(written: _DayText, template: ItineraryDay) -> ItineraryDay:
    """模型只负责描述：地点、时段、耗时、营业时间、价格和当天备注一律以模板为准。

    时段对不上（模型增删或调换了时段）的那一天整体用模板。
    """
    if [slot.period for slot in written.slots] != [slot.period for slot in template.slots]:
        return template
    slots = [
        source.model_copy(update={"description": align_stated_facts(slot.description, source) if slot.description
                                  else source.description})
        for slot, source in zip(written.slots, template.slots)
    ]
    return template.model_copy(update={"slots": slots})


# 描述里写的价格、营业时间以字段为准。括号里顺带提到的别处（"顺路逛重逢1980街区（门票 35 元）"）不动。
_STATED_PRICE = re.compile(r"((?:门票|人均)(?:约)?\s*)(\d+(?:\.\d+)?)(\s*元)")
_STATED_WINDOW = re.compile(r"\d{1,2}:\d{2}\s*[-–~至]\s*\d{1,2}:\d{2}")
_ASIDE = re.compile(r"（[^）]*）|\([^)]*\)")
# 路上耗时的说法："步行约 8 分钟""约 20 分钟车程""打车约 15 分钟"，以及写混了的"步行约 34 分钟车程"
_STATED_TRAVEL = re.compile(
    r"(?:步行|走路)\s*约?\s*\d+\s*分钟(?:车程)?|(?:车程|开车|打车|驾车)\s*约?\s*\d+\s*分钟|约?\s*\d+\s*分钟\s*车程"
)


def align_stated_facts(description: str, slot: TimeSlot) -> str:
    """模型改写描述时偶尔把人均 70 写成 74：把正文里的价格、营业时间和路上耗时改回字段里的数。

    路上耗时只改第一处（这一段路）；"步行约 34 分钟车程"这种步行、车程写混的也按 travel_mode 改对。
    """
    travel = None
    if slot.travel_minutes is not None and slot.travel_mode:
        travel = (f"步行约 {slot.travel_minutes} 分钟" if slot.travel_mode == "walk"
                  else f"约 {slot.travel_minutes} 分钟车程")
    pending = [travel]

    def fix_travel(match: re.Match) -> str:
        if pending and pending[0]:
            return pending.pop()
        return match.group(0)

    def fix(segment: str) -> str:
        if travel:
            segment = _STATED_TRAVEL.sub(fix_travel, segment)
        if slot.estimated_cost is not None:
            segment = _STATED_PRICE.sub(lambda m: f"{m.group(1)}{slot.estimated_cost:g}{m.group(3)}", segment)
        if slot.opening_window and _STATED_WINDOW.fullmatch(slot.opening_window):
            segment = _STATED_WINDOW.sub(slot.opening_window, segment)
        return segment

    parts, last = [], 0
    for aside in _ASIDE.finditer(description):
        parts.extend([fix(description[last:aside.start()]), aside.group(0)])
        last = aside.end()
    parts.append(fix(description[last:]))
    return "".join(parts)


def assemble_draft(
    requirement: TravelRequirement,
    results: list[WorkerResult],
    itinerary: list[ItineraryDay],
    *,
    governance_warnings: list[str] | None = None,
) -> TravelPlanDraft:
    evidence_by_id: dict[str, Any] = {}
    for result in results:
        for item in result.evidence:
            key = item.id or f"{item.source}:{item.content}"
            evidence_by_id.setdefault(key, item)
    evidence = list(evidence_by_id.values())
    warnings = [*(governance_warnings or []), *(warning for result in results for warning in result.warnings)]
    degraded_reason = None
    runtime_results = [result for result in results if not result.is_mock]
    if runtime_results and all(result.status in {"unavailable", "failed"} for result in runtime_results):
        degraded_reason = "worker_unavailable"
    elif any(result.status in {"partial", "unavailable", "failed"} for result in runtime_results):
        degraded_reason = "provider_degraded"
    if degraded_reason is not None:
        warnings.append(f"planning_degraded:{degraded_reason}")
    return finalize_plan(TravelPlanDraft(
        requirement=requirement,
        itinerary=itinerary,
        worker_results=results,
        evidence=evidence,
        warnings=list(dict.fromkeys(warnings)),
        status="degraded" if degraded_reason else "draft",
        degraded_reason=degraded_reason,
    ))


_CANDIDATE_WORKERS = {"attractions", "food", "hotel"}


def _hydrate_option_coordinates(results: list[WorkerResult], coordinates: dict[str, tuple[float, float]]) -> None:
    for result in results:
        if result.worker not in _CANDIDATE_WORKERS:
            continue
        for option in result.options:
            resolved = (
                coordinates.get(option.id)
                or coordinates.get(f"{result.worker}:{option.name}")
                or coordinates.get(f"{option.category}:{option.name}")
            )
            if resolved is not None:
                option.attributes.update(latitude=resolved[0], longitude=resolved[1])


def _options_for_itinerary(results: list[WorkerResult], itinerary: list[ItineraryDay]) -> list[CandidateOption]:
    titles = {
        slot.title
        for day in itinerary
        for slot in day.slots
        if not slot.title.startswith("自由") and not slot.title.endswith("分区自由活动")
    }
    notes = " ".join(note for day in itinerary for note in day.notes)
    return [
        option
        for result in results
        if result.worker in _CANDIDATE_WORKERS
        for option in result.options
        if option.name in titles or (result.worker == "hotel" and option.name in notes)
    ]


async def _geocode_itinerary_options(
    requirement: TravelRequirement,
    results: list[WorkerResult],
    itinerary: list[ItineraryDay],
) -> None:
    if not settings.enable_external_tools or not settings.effective_amap_key:
        return
    missing = [
        option for option in _options_for_itinerary(results, itinerary)
        if option.attributes.get("latitude") is None or option.attributes.get("longitude") is None
    ]
    if not missing:
        return
    try:
        from app.agents.route_graph import AmapRouteProvider, RouteGraphStore
        from app.agents.travel_time import place_from_option

        provider = AmapRouteProvider(store=RouteGraphStore())
        resolved = await provider.resolve_coordinates(
            requirement.destination, [place_from_option(option) for option in missing]
        )
        _hydrate_option_coordinates(results, resolved)
        _hydrate_option_coordinates(
            results,
            {
                f"{option.category}:{option.name}": resolved[option.id]
                for option in missing
                if option.id in resolved
            },
        )
    except Exception as exc:
        app_logger.warning(f"行程地点坐标补全失败: {type(exc).__name__}: {exc}")


def create_supervisor_graph(
    registry: Any | None = None,
    *,
    checkpointer=None,
    event_service: TaskEventService | None = None,
    planning_llm: Any | None = None,
):
    """创建按依赖分组、组内并行的 LangGraph。

    planning_llm 用于行程编排里的选点；不传时按规则选点（测试和无 Key 环境）。
    """
    registry = registry or create_default_subagent_registry()
    governance = EvidenceGovernanceService()

    async def emit(state: SupervisorState, event_type: str, payload: dict | None = None):
        if event_service is not None:
            await event_service.emit(
                task_id=state["task_id"],
                user_id=state["user_id"],
                conversation_id=state.get("conversation_id"),
                event_type=event_type,
                payload=payload,
            )

    async def planner_node(state: SupervisorState) -> dict[str, Any]:
        requirement = TravelRequirement.model_validate(state["requirement"])
        tasks = create_research_plan(requirement)
        groups = [[task.id for task in group] for group in parallel_groups(tasks)]
        await emit(state, "task_created", {"destination": requirement.destination})
        await emit(state, "plan_created", {"tasks": [task.model_dump(mode="json") for task in tasks]})
        return {
            "tasks": [task.model_dump(mode="json") for task in tasks],
            "groups": groups,
            "group_index": 0,
            "status": "planned",
        }

    async def dispatch_node(state: SupervisorState) -> dict[str, Any]:
        return {}

    def route_group(state: SupervisorState):
        groups = state.get("groups", [])
        index = state.get("group_index", 0)
        if index >= len(groups):
            return "route_planner"
        task_ids = set(groups[index])
        tasks = [task for task in state.get("tasks", []) if task["id"] in task_ids]
        completed = _worker_result_mapping(state.get("worker_results", {}))
        return [
            Send(
                "run_worker",
                {
                    "requirement": state["requirement"],
                    "task": task,
                    # 只把依赖任务的结果交给这个 Worker（如交通要用景点/住宿/美食候选）；
                    # 这些结果已经过 worker 节点的证据治理。
                    "worker_results": {
                        dependency: completed[dependency]
                        for dependency in task.get("dependencies", [])
                        if dependency in completed
                    },
                    "task_id": state["task_id"],
                    "user_id": state["user_id"],
                    "conversation_id": state.get("conversation_id"),
                },
            )
            for task in tasks
        ]

    async def worker_node(state: SupervisorState) -> dict[str, Any]:
        requirement = TravelRequirement.model_validate(state["requirement"])
        task = ResearchTask.model_validate(state["task"])
        await emit(state, "worker_started", {"task_id": task.id, "worker": task.task_type})

        async def emit_worker_event(event_type: str, payload: dict[str, Any] | None = None):
            await emit(
                state,
                event_type,
                {
                    "task_id": task.id,
                    "worker": task.task_type,
                    **(payload or {}),
                },
            )

        is_mock = False
        response: SubagentResponse | None = None
        try:
            raw_result = await registry.run(
                task,
                requirement,
                **supported_kwargs(
                    registry.run,
                    event_callback=emit_worker_event,
                    # 只有带依赖的任务（交通）需要前一批的结果。
                    prior_results=_worker_results_from_state(state) if task.dependencies else None,
                ),
            )
            response = _coerce_subagent_response(raw_result)
            # 是否来自本地模拟资料只看证据来源，这是 is_mock 的唯一判定口径。
            is_mock = evidence_is_mock(response.evidence)
            if response.research_report and response.research_report.conflicts:
                await emit_worker_event(
                    "research_conflict",
                    {"conflict_count": len(response.research_report.conflicts)},
                )
            result = _subagent_response_to_worker_result(response, governance, is_mock=is_mock)
        except Exception:
            response = None
            result = WorkerResult(
                task_id=task.id,
                worker=task.task_type,
                status="failed",
                summary="Domain subagent execution failed.",
                warnings=["subagent_error:supervisor_worker_failed"],
                is_mock=is_mock,
            )
        await emit(state, "worker_completed", result.model_dump(mode="json"))
        if result.evidence:
            await emit(state, "evidence_collected", {"task_id": task.id, "count": len(result.evidence)})
        return {
            "worker_results": {task.id: result.model_dump(mode="json")},
            "subagent_responses": {task.id: response.model_dump(mode="json")} if response else {},
        }

    async def advance_node(state: SupervisorState) -> dict[str, Any]:
        return {"group_index": state.get("group_index", 0) + 1}

    async def route_planner_node(state: SupervisorState) -> dict[str, Any]:
        requirement = TravelRequirement.model_validate(state["requirement"])
        reviewed = governance.review(_subagent_responses_from_state(state))
        preliminary = _worker_result_mapping(state.get("worker_results", {}))
        results = [
            _reviewed_response_to_worker_result(
                response,
                # 治理复核后重建结果时同样要按证据兜底，否则 worker 节点推导出的
                # mock 标记会在这一步被 preliminary 里的缺省值悄悄抹掉。
                is_mock=bool(preliminary.get(response.task_id, {}).get("is_mock", False))
                or evidence_is_mock(response.evidence),
            )
            for response in reviewed.responses
        ]
        resolved_coordinates = {
            key: coordinates
            for response in reviewed.responses
            if response.worker == "transport"
            for key, coordinates in response.resolved_coordinates.items()
        }
        _hydrate_option_coordinates(results, resolved_coordinates)
        if settings.enable_external_tools and settings.effective_amap_key:
            preview, _ = schedule_by_rules(requirement, results)
            await _geocode_itinerary_options(requirement, results, preview)
        itinerary, scheduling_warnings = await plan_itinerary(requirement, results, llm=planning_llm)
        if requirement.origin and settings.mcp_12306_url and itinerary:
            from app.mcp_core.adapters.rail import Rail12306Adapter

            rail = Rail12306Adapter()

            def replace_transport_note(day: ItineraryDay, note: str) -> None:
                index = next((i for i, value in enumerate(day.notes) if value.startswith(TRANSPORT_NOTE_PREFIX)), None)
                if index is not None:
                    day.notes[index] = note

            journeys = [
                (itinerary[0], requirement.origin, requirement.destination, requirement.departure_date, "出发"),
                (itinerary[-1], requirement.destination, requirement.origin, itinerary[-1].date, "返程"),
            ]
            for day, origin, destination, travel_date, label in journeys:
                evidence, summary = await rail.query(origin, destination, travel_date)
                if not evidence:
                    continue
                replace_transport_note(
                    day,
                    f"{TRANSPORT_NOTE_PREFIX}{label} {origin}→{destination}：{summary}",
                )
                results.append(WorkerResult(
                    task_id=f"rail_12306:{label}:{travel_date.isoformat()}",
                    worker="transport",
                    status="completed",
                    summary=summary,
                    evidence=evidence,
                ))
        await _geocode_itinerary_options(requirement, results, itinerary)
        await emit(state, "route_planned", {"days": len(itinerary)})
        return {
            "itinerary": [day.model_dump(mode="json") for day in itinerary],
            "worker_results": {result.task_id: result.model_dump(mode="json") for result in results},
            "warnings": [*reviewed.warnings, *scheduling_warnings],
        }

    async def synthesizer_node(state: SupervisorState) -> dict[str, Any]:
        requirement = TravelRequirement.model_validate(state["requirement"])
        results = _worker_results_from_state(state)
        template = [ItineraryDay.model_validate(value) for value in state.get("itinerary", [])]
        itinerary = await synthesize_itinerary_with_llm(requirement, results, template)
        draft = assemble_draft(
            requirement,
            results,
            itinerary,
            governance_warnings=state.get("warnings", []),
        )
        await emit(state, "plan_generated", {"days": len(draft.itinerary), "warnings": len(draft.warnings)})
        await emit(state, "task_completed", {"status": draft.status})
        return {
            "draft": draft.model_dump(mode="json"),
            "status": "completed",
            "warnings": draft.warnings,
        }

    workflow = StateGraph(SupervisorState)
    workflow.add_node("planner", planner_node)
    workflow.add_node("dispatch", dispatch_node)
    workflow.add_node("run_worker", worker_node)
    workflow.add_node("advance", advance_node)
    workflow.add_node("route_planner", route_planner_node)
    workflow.add_node("synthesize", synthesizer_node)
    workflow.add_edge(START, "planner")
    workflow.add_edge("planner", "dispatch")
    workflow.add_conditional_edges("dispatch", route_group, ["run_worker", "route_planner"])
    workflow.add_edge("run_worker", "advance")
    workflow.add_edge("advance", "dispatch")
    workflow.add_edge("route_planner", "synthesize")
    workflow.add_edge("synthesize", END)
    return workflow.compile(checkpointer=checkpointer)


async def run_travel_planning(
    requirement: TravelRequirement,
    registry: Any | None = None,
    *,
    checkpointer=None,
    event_service: TaskEventService | None = None,
    task_id: str | None = None,
    user_id: str = "anonymous",
    conversation_id: str | None = None,
    planning_llm: Any | None = None,
) -> TravelPlanDraft:
    """供 API、测试和后台任务调用的结构化规划入口。"""
    task_id = task_id or uuid4().hex
    graph = create_supervisor_graph(
        registry, checkpointer=checkpointer, event_service=event_service, planning_llm=planning_llm
    )
    try:
        result = await graph.ainvoke(
            {
                "requirement": requirement.model_dump(mode="json"),
                "worker_results": {},
                "warnings": [],
                "task_id": task_id,
                "user_id": user_id,
                "conversation_id": conversation_id,
            },
            config={"configurable": {"thread_id": task_id}},
        )
    except Exception as exc:
        if event_service is not None:
            await event_service.emit(
                task_id=task_id,
                user_id=user_id,
                conversation_id=conversation_id,
                event_type="task_failed",
                payload={"error": type(exc).__name__},
            )
        raise
    return TravelPlanDraft.model_validate(result["draft"])



