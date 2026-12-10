"""线路 1 的 ReAct 循环（模型和工具都是假的，不访问网络）。"""

import json
import uuid

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import StructuredTool
from pydantic import BaseModel

from app.services import chat_flow as chat
from app.schemas.slots import SlotUpdate, TripSlots
from app.schemas.tools import MainAgentDecision
from app.services import react_agent
from app.services.react_agent import MAX_TOOL_ROUNDS, ToolOutcome, run_react_agent
from app.services.slots import InMemorySlotRepository

from tests.test_chat_main_agent_flow import RecordingSession, SessionAwareRecordingRepository, session_factory


class ScriptedLLM:
    """按顺序返回预设回复；记录每次收到的消息和是否绑定了工具。"""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.bound_tools = None

    def bind_tools(self, tools):
        self.bound_tools = [tool.name for tool in tools]
        return _Bound(self, with_tools=True)

    async def ainvoke(self, messages):
        return await self._reply(messages, with_tools=False)

    async def _reply(self, messages, *, with_tools):
        self.calls.append({"messages": list(messages), "with_tools": with_tools})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class _Bound:
    def __init__(self, llm, *, with_tools):
        self.llm, self.with_tools = llm, with_tools

    async def ainvoke(self, messages):
        return await self.llm._reply(messages, with_tools=self.with_tools)


def call(name, call_id="c1", **args):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


class _QueryArgs(BaseModel):
    query: str


def tool(name, handler):
    return StructuredTool.from_function(coroutine=handler, name=name, description=name, args_schema=_QueryArgs)


async def found(query: str) -> ToolOutcome:
    return ToolOutcome(text=f"查到：{query} 的资料", evidence_count=2)


async def nothing(query: str) -> ToolOutcome:
    return ToolOutcome(text="本地资料里没有查到相关内容。", status="empty")


async def broken(query: str) -> ToolOutcome:
    raise TimeoutError("tool down")


@pytest.mark.asyncio
async def test_answers_directly_when_no_tool_is_needed():
    llm = ScriptedLLM([AIMessage(content="成都最适合春秋去。")])

    result = await run_react_agent("成都什么时候去好", [], TripSlots(), llm=llm, tools=[tool("search", found)])

    assert result.answer == "成都最适合春秋去。"
    assert result.steps == []
    assert llm.bound_tools == ["search"]


@pytest.mark.asyncio
async def test_calls_a_tool_then_answers_from_its_result():
    llm = ScriptedLLM([call("search", query="成都 景点"), AIMessage(content="成都有大熊猫基地。")])
    seen_calls, seen_results = [], []

    async def on_call(payload):
        seen_calls.append(payload)

    async def on_result(payload):
        seen_results.append(payload)

    result = await run_react_agent(
        "成都有什么好玩的",
        [{"role": "user", "content": "想出去玩"}, {"role": "assistant", "content": "想去哪？"}],
        TripSlots(destination="成都", adults=2),
        llm=llm,
        tools=[tool("search", found)],
        on_tool_call=on_call,
        on_tool_result=on_result,
    )

    assert result.answer == "成都有大熊猫基地。"
    assert [(step.tool, step.arguments, step.outcome.status) for step in result.steps] == [
        ("search", {"query": "成都 景点"}, "completed")
    ]
    assert seen_calls == [{"call_id": "c1", "tool": "search", "arguments": {"query": "成都 景点"}}]
    assert seen_results[0]["result"]["evidence_count"] == 2
    # 第二次调用模型时，工具结果已经作为 ToolMessage 放进了上下文。
    second = llm.calls[1]["messages"]
    assert isinstance(second[-1], ToolMessage) and "成都 景点 的资料" in second[-1].content
    # 系统提示里带着当前槽位，历史对话也带上了。
    first = llm.calls[0]["messages"]
    assert '"destination":"成都"' in first[0].content and '"adults":2' in first[0].content
    assert [message.content for message in first[1:]] == ["想出去玩", "想去哪？", "成都有什么好玩的"]


@pytest.mark.asyncio
async def test_can_chain_several_tool_rounds():
    llm = ScriptedLLM(
        [
            call("search", "c1", query="成都"),
            call("lookup", "c2", query="西安"),
            AIMessage(content="两个城市都不错。"),
        ]
    )

    result = await run_react_agent(
        "成都和西安哪个好", [], TripSlots(), llm=llm, tools=[tool("search", found), tool("lookup", found)]
    )

    assert [step.tool for step in result.steps] == ["search", "lookup"]
    assert result.answer == "两个城市都不错。"


@pytest.mark.asyncio
async def test_empty_and_failing_tools_are_reported_to_the_model_not_raised():
    llm = ScriptedLLM(
        [
            AIMessage(content="", tool_calls=[
                {"name": "empty", "args": {"query": "漠河"}, "id": "c1"},
                {"name": "broken", "args": {"query": "漠河"}, "id": "c2"},
                {"name": "missing", "args": {"query": "漠河"}, "id": "c3"},
            ]),
            AIMessage(content="没有查到漠河的资料。"),
        ]
    )

    result = await run_react_agent(
        "漠河怎么样", [], TripSlots(), llm=llm, tools=[tool("empty", nothing), tool("broken", broken)]
    )

    assert [step.outcome.status for step in result.steps] == ["empty", "failed", "failed"]
    assert result.steps[2].outcome.warnings == ["react_tool_error:unknown_tool"]
    assert result.answer == "没有查到漠河的资料。"


@pytest.mark.asyncio
async def test_stops_after_the_round_limit_and_forces_a_final_answer():
    replies = [call("search", f"c{index}", query="成都") for index in range(MAX_TOOL_ROUNDS)]
    llm = ScriptedLLM([*replies, AIMessage(content="先说这些。")])

    result = await run_react_agent("成都", [], TripSlots(), llm=llm, tools=[tool("search", found)])

    assert len(result.steps) == MAX_TOOL_ROUNDS
    assert result.answer == "先说这些。"
    assert llm.calls[-1]["with_tools"] is False  # 最后一次不再给工具


@pytest.mark.asyncio
async def test_real_tools_are_registered_with_argument_schemas():
    tools = {item.name: item for item in react_agent.build_react_tools()}

    assert set(tools) == {
        "search_travel_knowledge", "research_topic", "estimate_travel_time", "estimate_trip_cost", "recommend_cities"
    }
    assert set(tools["research_topic"].args_schema.model_fields) == {"destination", "topic", "question", "deep"}


@pytest.mark.asyncio
async def test_travel_time_tool_does_not_invent_minutes_without_route_data(monkeypatch):
    from app.agents import travel_time

    monkeypatch.setattr(
        travel_time,
        "default_travel_time_service",
        lambda: travel_time.TravelTimeService([travel_time.DistrictEstimateProvider()]),
    )

    outcome = await react_agent._estimate_travel_time("成都", ["熊猫基地", "宽窄巷子", "熊猫基地"])

    assert outcome.status == "empty" and outcome.evidence_count == 0
    assert "需实时确认" in outcome.text and "分钟" not in outcome.text
    assert outcome.warnings == ["travel_time_estimated:no_route_data"]


# ---------------------------------------------------------------- 对话层


def _configure_chat(monkeypatch, decision, llm):
    class Agent:
        async def decide(self, message, context, slots=None):
            return decision

    session = RecordingSession([])
    monkeypatch.setattr(chat, "async_session_maker", session_factory(session))
    monkeypatch.setattr(chat, "MainAgentService", lambda: Agent())
    monkeypatch.setattr(chat, "PostgresToolInvocationRepository", lambda: SessionAwareRecordingRepository())
    monkeypatch.setattr(chat, "_react_llm", lambda: llm)
    monkeypatch.setattr(chat, "build_react_tools", lambda registry=None: [tool("search_travel_knowledge", found)])
    return session


async def _stream(message, repository=None):
    return [
        json.loads(frame.removeprefix("data: ").strip())
        async for frame in chat.generate_sse_stream(
            str(uuid.uuid4()), message, str(uuid.uuid4()), slot_repository=repository or InMemorySlotRepository()
        )
    ]


@pytest.mark.asyncio
async def test_route_one_streams_each_tool_step_then_the_answer(monkeypatch):
    llm = ScriptedLLM([call("search_travel_knowledge", query="成都 美食"), AIMessage(content="成都的火锅很有名。")])
    session = _configure_chat(
        monkeypatch, MainAgentDecision(action="answer_open_question", reason="q"), llm
    )

    events = await _stream("成都有什么好吃的")

    assert [event["type"] for event in events] == ["tool_call", "tool_result", "token", "done"]
    assert events[0]["tool"] == "search_travel_knowledge"
    assert events[1]["status"] == "completed"
    assert events[2]["content"] == "成都的火锅很有名。"
    saved = session.saved_messages[-1]
    assert saved.content == "成都的火锅很有名。"
    assert saved.extra_info["react_steps"] == [
        {"tool": "search_travel_knowledge", "arguments": {"query": "成都 美食"}, "status": "completed"}
    ]


@pytest.mark.asyncio
async def test_recommendation_answer_still_records_candidate_cities(monkeypatch):
    llm = ScriptedLLM([AIMessage(content="推荐你去成都。")])
    _configure_chat(
        monkeypatch,
        MainAgentDecision(action="recommend_destination", reason="r", slot_update=SlotUpdate()),
        llm,
    )
    repository = InMemorySlotRepository()
    conversation_id = str(uuid.uuid4())

    frames = [
        frame
        async for frame in chat.generate_sse_stream(
            conversation_id, "推荐个地方", str(uuid.uuid4()), slot_repository=repository
        )
    ]

    assert len(frames) == 2  # token + done
    assert (await repository.get(conversation_id)).suggested_destinations == ["成都"]


@pytest.mark.asyncio
async def test_react_failure_falls_back_to_the_fixed_answer_path(monkeypatch):
    llm = ScriptedLLM([TimeoutError("model down")])
    _configure_chat(monkeypatch, MainAgentDecision(action="answer_open_question", reason="q"), llm)

    async def fixed_answer(_message):
        return "为你找到以下相关资料。"

    monkeypatch.setattr(chat, "answer_open_question", fixed_answer)

    events = await _stream("成都有什么好玩的")

    assert [event["type"] for event in events] == ["token", "done"]
    assert events[0]["content"] == "为你找到以下相关资料。"


@pytest.mark.asyncio
async def test_planning_intent_never_enters_the_react_loop(monkeypatch):
    llm = ScriptedLLM([])  # 被调用就会因为没有预设回复而报错
    _configure_chat(
        monkeypatch,
        MainAgentDecision(
            action="collect_trip_requirements", reason="p", slot_update=SlotUpdate(destination="成都")
        ),
        llm,
    )

    events = await _stream("帮我规划成都旅行")

    assert [event["type"] for event in events] == ["tool_call", "done"]
    assert events[0]["tool"] == "collect_trip_requirements"
    assert llm.calls == []


class _StreamingLLM:
    """先流式回答，或先说半句再调工具；用来测 on_token 的增量和撤回。"""

    def __init__(self, rounds):
        self.rounds = list(rounds)

    def bind_tools(self, _tools):
        return self

    async def astream(self, _messages):
        from langchain_core.messages import AIMessageChunk

        for chunk in self.rounds.pop(0):
            yield AIMessageChunk(**chunk)

    async def ainvoke(self, _messages):  # pragma: no cover - 流式路径不该走到这里
        raise AssertionError("streaming model should not be invoked")


@pytest.mark.asyncio
async def test_final_answer_is_streamed_and_a_preamble_before_tool_calls_is_withdrawn():
    from app.schemas.slots import TripSlots
    from app.services.react_agent import run_react_agent

    llm = _StreamingLLM([
        [{"content": "让我查"}, {"content": "", "tool_call_chunks": [
            {"name": "search_travel_knowledge", "args": '{"query": "成都"}', "id": "c1", "index": 0}
        ]}],
        [{"content": "成都"}, {"content": "很好玩。"}],
    ])
    tokens = []

    async def on_token(kind, text):
        tokens.append((kind, text))

    result = await run_react_agent("成都怎么样", [], TripSlots(), llm=llm, tools=[], on_token=on_token)

    assert tokens == [("delta", "让我查"), ("reset", ""), ("delta", "成都"), ("delta", "很好玩。")]
    assert result.answer == "成都很好玩。"
    assert [step.tool for step in result.steps] == ["search_travel_knowledge"]


@pytest.mark.asyncio
async def test_streamed_answer_is_not_sent_twice(monkeypatch):
    llm = _StreamingLLM([[{"content": "成都"}, {"content": "的火锅很有名。"}]])
    session = _configure_chat(monkeypatch, MainAgentDecision(action="answer_open_question", reason="q"), llm)

    events = await _stream("成都有什么好吃的")

    tokens = [event["content"] for event in events if event["type"] == "token"]
    assert tokens == ["成都", "的火锅很有名。"]
    assert events[-1]["type"] == "done"
    assert session.saved_messages[-1].content == "成都的火锅很有名。"


@pytest.mark.asyncio
async def test_trip_cost_is_estimated_from_catalog_prices_and_unknown_cities_say_so():
    from app.services.react_agent import _estimate_trip_cost

    covered = await _estimate_trip_cost("成都", 3, 2)
    uncovered = await _estimate_trip_cost("漠河", 2, 1)

    assert covered.status == "completed" and "合计约" in covered.text and "2 晚" in covered.text
    assert uncovered.status == "empty" and "无法估算" in uncovered.text


@pytest.mark.asyncio
async def test_recommend_cities_tool_passes_conditions_to_the_shared_recommender(monkeypatch):
    from app.services import destination_recommender
    from app.services.react_agent import _recommend_cities

    seen = {}

    async def fake(partial, context=None):
        seen.update(partial=partial, context=context)
        return destination_recommender.DestinationRecommendation(answer="推荐上海", cities=["上海"])

    monkeypatch.setattr(destination_recommender, "recommend_destinations", fake)

    outcome = await _recommend_cities(days=2, interests=["亲子"], children=1)

    assert outcome.text == "推荐上海" and outcome.status == "completed"
    assert seen == {"partial": {"days": 2}, "context": {"styles": ["亲子"], "children": 1}}


def test_system_prompt_uses_shanghai_today(monkeypatch):
    from datetime import date, datetime, timezone

    from app.schemas.slots import TripSlots
    from app.services.react_agent import _system_prompt
    from app.utils import time as shanghai_time

    class FixedDatetime:
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 31, 16, 30, tzinfo=timezone.utc)

    monkeypatch.setattr(shanghai_time, "datetime", FixedDatetime)

    assert date(2027, 1, 1).isoformat() in _system_prompt(TripSlots())


@pytest.mark.asyncio
async def test_knowledge_search_never_returns_another_citys_material(monkeypatch):
    from app.rag import local_knowledge
    from app.schemas.planning import Evidence
    from app.services import react_agent

    class Knowledge:
        def search(self, _query):
            return [Evidence(content="成都住宿推荐春熙路片区", source="成都攻略", metadata={"destination": "成都"})]

    monkeypatch.setattr(local_knowledge, "get_local_knowledge_service", lambda: Knowledge())

    outcome = await react_agent._search_travel_knowledge("住宿片区", destination="杭州")

    assert outcome.status == "empty" and "成都" not in outcome.text
