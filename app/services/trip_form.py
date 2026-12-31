"""规划表单提交后的流程：推荐目的地，或认领调用、执行 Supervisor 规划并以 SSE 返回。

从 app/api/v1/tools.py 移出。路由层只把这里抛出的 ToolResultError 转成 HTTP 错误；
认领、心跳续租、研究事件转发、结果落库和草稿持久化都在这里。
"""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import aclosing, suppress
from datetime import timedelta
from typing import Any

from app import trial_transport
from app.agents import factory as agent_factory
from app.api.sse import SSEEventBuilder, sse
from app.core.checkpointer import get_checkpointer
from app.governance.drafts import PostgresDraftRepository, save_trip_draft
from app.governance.events import (
    PublishingEventRepository,
    TaskEventService,
    task_event_to_sse_event,
)
from app.governance.postgres import PostgresEventRepository
from app.governance.tool_invocations import PostgresToolInvocationRepository
from app.models.base import async_session_maker
from app.models.message import Message
from app.planning.intake import resolve_for_user, resolve_trip
from app.schemas.events import SSEEvent
from app.schemas.planning import TravelRequirement
from app.schemas.slots import SlotUpdate
from app.schemas.tools import ToolResultRequest
from app.services.destination_recommender import recommend_destinations
from app.services.plan_render import render_plan_markdown
from app.services.slots import (
    PostgresSlotRepository,
    apply_slot_update,
    confirm_slots,
    load_slots,
    store_slots,
)
from app.utils.logger import app_logger
from app.utils.time import shanghai_today

PROCESSING_LEASE_TIMEOUT = timedelta(minutes=2)


class ToolResultError(Exception):
    """提交不合法或调用状态不允许处理；路由层按 status_code 转成 HTTP 错误。"""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


async def run_travel_planning(*args, **kwargs):
    """Compatibility seam for tests and callers replacing the planning runner."""
    return await agent_factory.run_travel_planning(*args, **kwargs)


class ProcessingLeaseLostError(RuntimeError):
    pass


async def save_assistant_message(conversation_id: str, content: str, extra_info: dict) -> None:
    async with async_session_maker() as db:
        message = Message(
            conversation_id=conversation_id,
            role="assistant",
            content=content,
            extra_info=extra_info,
        )
        db.add(message)
        await db.commit()
        await db.refresh(message)


_NOTES_PROMPT = (
    "用户在行程表单的“补充要求”里写了一段话。提取其中的游玩兴趣（styles）、口味或忌口（food_preferences）、"
    "点名要去的具体地点（must_visit）、不想去的地点（avoid_places）、要轻松些的第几天（relaxed_days）、"
    "人数（adults/children）、出发城市（origin）和总预算（budget，元，人均要乘以人数）。"
    "节奏要求（别太赶、轻松一点）和同行人的情况（老人、小孩）按原话记进 styles，不要概括。目的地、日期、天数以表单为准，不要填。没提到的留空。"
)
# 目的地、日期、天数以表单为准：补充要求里即使提到也不改。
_FORM_OWNED = {"destination": None, "departure_date": None, "days": None}


async def extract_note_slots(notes: str, llm: Any | None = None) -> SlotUpdate | None:
    if llm is None:
        from app.core.llm import get_llm

        llm = get_llm()
    try:
        update = SlotUpdate.model_validate(await llm.with_structured_output(SlotUpdate).ainvoke(
            [{"role": "system", "content": _NOTES_PROMPT}, {"role": "user", "content": notes}]
        ))
    except Exception as exc:
        app_logger.warning(f"补充要求解析失败，按没有补充处理: {type(exc).__name__}: {exc}")
        return None
    return update.model_copy(update=_FORM_OWNED)


async def apply_form_notes(
    repository, conversation_id: str | None, notes: str, arguments: dict | None, llm: Any | None = None
) -> dict:
    """把补充要求解析成槽位，写回会话，并并进这次规划的需求上下文；失败时原样返回。"""
    arguments = dict(arguments or {})
    notes = notes.strip()
    if not notes or not conversation_id:
        return arguments
    update = await extract_note_slots(notes, llm)
    if update is None:
        return arguments
    slots = await load_slots(repository, conversation_id)
    slots, dropped = apply_slot_update(slots, update, user_text=notes, today=shanghai_today())
    if dropped:
        app_logger.info(f"补充要求里没有依据的槽位被丢弃: {dropped}")
    await store_slots(repository, conversation_id, slots)
    arguments["requirement_context"] = {**(arguments.get("requirement_context") or {}), **slots.requirement_context()}
    return arguments


def build_requirement(form_result: dict, arguments: dict | None) -> TravelRequirement:
    """Synchronous planning contract for clients without an account."""
    return resolve_trip(form_result, arguments)


async def processing_heartbeat(
    repository,
    call_id: str,
    user_id: str,
    claim_version: int,
    lease_timeout: timedelta,
    lease_lost: asyncio.Event,
) -> None:
    interval = max(lease_timeout.total_seconds() / 3, 0.01)
    try:
        while True:
            await asyncio.sleep(interval)
            if not await repository.renew_processing(call_id, user_id, claim_version):
                lease_lost.set()
                return
    except asyncio.CancelledError:
        raise
    except Exception:
        lease_lost.set()


async def stop_processing_heartbeat(heartbeat_task: asyncio.Task | None) -> None:
    if heartbeat_task is None:
        return
    heartbeat_task.cancel()
    with suppress(asyncio.CancelledError):
        await heartbeat_task


async def cancel_and_await_task(task: asyncio.Task | None) -> None:
    if task is None:
        return
    if not task.done():
        task.cancel()
    with suppress(asyncio.CancelledError, Exception):
        await task


async def existing_completion_stream(call_id: str, conversation_id: str, result: dict | None):
    event = SSEEventBuilder(call_id, conversation_id)

    durable = result if isinstance(result, dict) else {}
    task_id = durable.get("task_id", call_id)
    assistant_result = durable.get("assistant_result", result)
    assistant_markdown = durable.get(
        "assistant_markdown", "A travel-planning task has already been submitted."
    )
    yield sse(
        event(
            "result",
            {"task_id": task_id, "status": "completed", "result": assistant_result},
        )
    )
    yield sse(event("token", {"content": assistant_markdown}))
    yield sse(event("done"))


async def processing_stream(call_id: str, conversation_id: str):
    event = SSEEventBuilder(call_id, conversation_id)

    yield sse(
        event(
            "tool_result",
            {
                "tool": "collect_trip_requirements",
                "status": "processing",
                "terminal": False,
            },
        )
    )
    yield sse(event("done"))


async def tool_result_stream(call_id: str, data: ToolResultRequest, user_id: str, record):
    event = SSEEventBuilder(call_id, record.conversation_id)

    def research_event_frame(research_event: SSEEvent) -> str:
        research_event.sequence = event.next_sequence()
        return sse(research_event.legacy_payload())

    claim_version = None
    repository = None
    heartbeat_task = None
    planning_task = None
    research_event_task = None
    processing_guard = None
    planning_completed = False
    try:
        repository = PostgresToolInvocationRepository()

        if data.status == "recommend_destination":
            if record.status == "processing":
                async for frame in processing_stream(call_id, record.conversation_id):
                    yield frame
                return
            updated = await repository.update_partial(call_id, user_id, data.partial_values)
            if updated is None:
                raise ValueError("Tool invocation is unavailable")

            recommendation = await recommend_destinations(
                updated.partial_values, (record.arguments or {}).get("requirement_context")
            )
            answer = recommendation.answer
            tool_result = {
                "tool": data.tool,
                "status": "awaiting_destination",
                "partial_values": updated.partial_values,
                "suggested_destinations": recommendation.cities,
            }
            await save_assistant_message(
                record.conversation_id,
                answer,
                {"tool_result": tool_result},
            )
            yield sse(event("token", {"content": answer}))
            yield sse(event("tool_result", tool_result))
            yield sse(event("done"))
            return

        if data.status != "completed" or data.result is None:
            raise ValueError("A completed tool result requires destination, departure_date, and days")

        # 没写补充要求时不带空的 notes，保持和原来的确认结果一致
        confirmed_result = data.result.model_dump(mode="json", exclude=set() if data.result.notes else {"notes"})
        acquire_guard = getattr(repository, "acquire_processing_guard", None)
        if acquire_guard is not None:
            processing_guard = await acquire_guard()
        claim = await repository.claim_processing(
            call_id, user_id, PROCESSING_LEASE_TIMEOUT
        )
        if claim is None:
            raise ValueError("Tool invocation is unavailable")
        if not claim.claimed:
            if claim.record.status == "completed":
                async for frame in existing_completion_stream(
                    call_id, claim.record.conversation_id, claim.record.result
                ):
                    yield frame
            elif claim.record.status == "processing":
                async for frame in processing_stream(call_id, claim.record.conversation_id):
                    yield frame
            else:
                raise ValueError("Tool invocation is not available for processing")
            return

        claim_version = claim.claim_version
        record = claim.record
        form_values = data.result.model_dump(exclude={"notes"})
        slot_repository = PostgresSlotRepository()
        await confirm_slots(slot_repository, record.conversation_id, form_values)
        arguments = await apply_form_notes(slot_repository, record.conversation_id, data.result.notes, record.arguments)
        requirement = await resolve_for_user(
            {**form_values, "notes": data.result.notes}, arguments, user_id=user_id,
        )
        research_events: asyncio.Queue[SSEEvent] = asyncio.Queue()

        async def publish_research_event(task_event):
            research_event = task_event_to_sse_event(task_event)
            if research_event is not None:
                await research_events.put(research_event)

        event_service = TaskEventService(
            PublishingEventRepository(PostgresEventRepository(), publish_research_event)
        )
        lease_lost = asyncio.Event()
        heartbeat_task = asyncio.create_task(
            processing_heartbeat(
                repository,
                call_id,
                user_id,
                claim_version,
                PROCESSING_LEASE_TIMEOUT,
                lease_lost,
            ),
            name=f"tool-result-heartbeat:{call_id}",
        )
        planning_task = asyncio.create_task(
            run_travel_planning(
                requirement,
                checkpointer=await get_checkpointer(),
                event_service=event_service,
                task_id=call_id,
                user_id=user_id,
                conversation_id=record.conversation_id,
            ),
            name=f"tool-result-planning:{call_id}",
        )
        try:
            while True:
                research_event_task = asyncio.create_task(
                    research_events.get(),
                    name=f"tool-result-research-event:{call_id}",
                )
                done, _pending = await asyncio.wait(
                    {planning_task, heartbeat_task, research_event_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if research_event_task in done:
                    yield research_event_frame(research_event_task.result())
                    research_event_task = None
                    continue

                await cancel_and_await_task(research_event_task)
                research_event_task = None
                if planning_task in done:
                    draft = planning_task.result()
                    planning_completed = True
                    break
                if heartbeat_task in done and lease_lost.is_set():
                    await cancel_and_await_task(planning_task)
                    planning_task = None
                    await stop_processing_heartbeat(heartbeat_task)
                    heartbeat_task = None
                    raise ProcessingLeaseLostError("processing lease lost")
            while not research_events.empty():
                yield research_event_frame(research_events.get_nowait())
        finally:
            await cancel_and_await_task(research_event_task)
            research_event_task = None
            if planning_task is not None and planning_task.done():
                planning_task = None
            await stop_processing_heartbeat(heartbeat_task)
            heartbeat_task = None
        if lease_lost.is_set() and not planning_completed:
            raise ProcessingLeaseLostError("processing lease lost")
        assistant_result = draft.model_dump(mode="json")
        assistant_content = json.dumps(assistant_result, ensure_ascii=False)
        if hasattr(draft, "itinerary") and hasattr(draft, "requirement"):
            assistant_content = render_plan_markdown(draft)
        durable_result = {
            "confirmed_result": confirmed_result,
            "task_id": call_id,
            "assistant_result": assistant_result,
            "assistant_markdown": assistant_content,
            "draft": assistant_result,
            "route": getattr(draft, "route", None),
        }
        tool_result = {
            "tool": data.tool,
            "status": "completed",
            "result": confirmed_result,
            "task_id": call_id,
        }
        async with async_session_maker() as db:
            async with db.begin():
                finished = await repository.finish_processing(
                    call_id,
                    user_id,
                    claim_version,
                    durable_result,
                    session=db,
                )
                if finished is None:
                    raise ValueError("Tool invocation processing claim was lost")
                db.add(
                    Message(
                        conversation_id=finished.conversation_id,
                        role="assistant",
                        content=assistant_content,
                        extra_info={
                            "tool_result": tool_result,
                            "assistant_result": assistant_result,
                        },
                    )
                )
        claim_version = None
        # 前端只走这条链路，草稿必须在这里落库：/planning/tasks 才是原先唯一
        # 调用 save_trip_draft 的地方，而 UI 从不访问它，于是
        # GET /planning/drafts/{cid} 永远 404，chat 的多轮上下文也拿不到
        # 上一版行程。落库失败不能吞掉已经算好的结果，因此单独 try。
        if finished.conversation_id:
            try:
                await save_trip_draft(
                    PostgresDraftRepository(),
                    user_id,
                    finished.conversation_id,
                    draft,
                )
            except Exception as exc:
                app_logger.warning(
                    f"行程草稿持久化失败，本次结果仍照常返回: task_id={call_id} "
                    f"error={type(exc).__name__}: {exc}"
                )
        yield sse(event("result", {"task_id": call_id, "status": "completed", "result": assistant_result}))
        yield sse(event("token", {"content": assistant_content}))
        yield sse(event("done"))
    except asyncio.CancelledError:
        await cancel_and_await_task(planning_task)
        await stop_processing_heartbeat(heartbeat_task)
        if repository is not None and claim_version is not None:
            with suppress(Exception):
                await repository.release_processing(call_id, user_id, claim_version)
        raise
    except Exception as exc:
        await cancel_and_await_task(planning_task)
        await stop_processing_heartbeat(heartbeat_task)
        if repository is not None and claim_version is not None:
            try:
                await repository.release_processing(call_id, user_id, claim_version)
            except Exception:
                pass
        yield sse(
            event(
                "error",
                {
                    "code": (
                        "processing_conflict"
                        if isinstance(exc, ProcessingLeaseLostError)
                        else "internal_error"
                    ),
                    "message": "Travel planning is temporarily unavailable. Please retry.",
                    "retryable": True,
                },
            )
        )
        yield sse(event("done"))
    finally:
        if repository is not None and processing_guard is not None:
            release_guard = getattr(repository, "release_processing_guard", None)
            if release_guard is not None:
                with suppress(Exception):
                    await release_guard(processing_guard)


async def open_tool_result_stream(call_id: str, data: ToolResultRequest, user_id: str) -> AsyncIterator[str]:
    """校验这次提交，返回对应的 SSE 流；不合法时抛 ToolResultError。"""
    repository = PostgresToolInvocationRepository()
    record = await repository.get_for_user(call_id, user_id)
    if record is None:
        raise ToolResultError(404, "Tool invocation not found")
    if record.tool != data.tool:
        raise ToolResultError(409, "Tool does not match invocation")
    if data.status == "completed" and data.result is None:
        raise ToolResultError(422, "Completed results require destination, departure_date, and days")
    if data.status == "cancelled":
        raise ToolResultError(422, "Cancelled tool results are not supported")
    if record.status == "completed" and data.status == "completed":
        return existing_completion_stream(call_id, record.conversation_id, record.result)
    if record.status not in {"pending", "processing"}:
        raise ToolResultError(409, "Tool invocation is not pending")
    return _scoped_result(call_id, data, user_id, record)


async def _scoped_result(call_id, data, user_id, record):
    # The verified invocation determines the task, never a client-provided tool ID.
    stream = tool_result_stream(call_id, data, user_id, record)
    async with trial_transport.scope(user_id, record.conversation_id), aclosing(stream):
        async for frame in stream:
            yield frame
