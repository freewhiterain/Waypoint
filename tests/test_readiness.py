"""Connection acquisition alone cannot prove a lazy pool is operational."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


@pytest.mark.asyncio
async def test_read_only_probes_accept_empty_results_and_never_extend_store_ttl():
    from app.core.readiness import persistence_readiness

    saver = SimpleNamespace(aget_tuple=AsyncMock(return_value=None))
    store = SimpleNamespace(aget=AsyncMock(return_value=None))
    status = await persistence_readiness(
        AsyncMock(return_value=saver), AsyncMock(return_value=store)
    )
    assert status == {"checkpointer": "ready", "store": "ready"}
    saver.aget_tuple.assert_awaited_once()
    query = saver.aget_tuple.await_args.args[0]["configurable"]
    assert query["thread_id"] == "__waypoint_readiness__"
    store.aget.assert_awaited_once_with(("__waypoint_readiness__",), "probe", refresh_ttl=False)


@pytest.mark.asyncio
@pytest.mark.parametrize("component", ["store", "checkpointer"])
async def test_read_failure_is_isolated_and_does_not_expose_internal_error(component, caplog):
    from app.core.readiness import persistence_readiness

    async def read(name):
        if name == component:
            raise RuntimeError("private connection failure marker")

    async def saver():
        async def find(config):
            await read("checkpointer")

        return SimpleNamespace(aget_tuple=find)

    async def memory():
        async def find(namespace, key, *, refresh_ttl):
            await read("store")

        return SimpleNamespace(aget=find)

    status = await persistence_readiness(saver, memory)
    expected = {"checkpointer": "ready", "store": "ready"}
    expected[component] = "unavailable"
    assert status == expected
    assert "private connection failure marker" not in caplog.text


@pytest.mark.asyncio
async def test_probes_start_concurrently_and_time_out_even_during_connection_acquisition():
    from app.core.readiness import persistence_readiness

    other_started = asyncio.Event()
    cancelled = asyncio.Event()

    async def saver():
        await other_started.wait()
        return SimpleNamespace(aget_tuple=AsyncMock(return_value=None))

    async def stuck_store():
        other_started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    status = await asyncio.wait_for(persistence_readiness(saver, stuck_store, timeout=0.1), 1)
    assert status == {"checkpointer": "ready", "store": "unavailable"}
    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_unresponsive_read_times_out_and_returns_degraded_to_caller():
    from app.core.readiness import persistence_readiness

    async def stuck(config):
        await asyncio.Event().wait()

    saver = SimpleNamespace(aget_tuple=stuck)
    store = SimpleNamespace(aget=AsyncMock(return_value=None))
    status = await asyncio.wait_for(
        persistence_readiness(
            AsyncMock(return_value=saver),
            AsyncMock(return_value=store),
            timeout=0.05,
        ),
        1,
    )
    assert status == {"checkpointer": "unavailable", "store": "ready"}


@pytest.mark.asyncio
async def test_health_route_detects_initialized_but_unusable_pool(monkeypatch):
    from app.api.v1 import health
    from app.config import settings
    from app.core import checkpointer, store
    from app.models import base

    @asynccontextmanager
    async def connection():
        yield SimpleNamespace(execute=AsyncMock())

    monkeypatch.setattr(base, "async_session_maker", connection)
    monkeypatch.setattr(settings, "redis_host", "")

    failed = SimpleNamespace(aget_tuple=AsyncMock(side_effect=TimeoutError()))
    ready = SimpleNamespace(aget=AsyncMock(return_value=None))
    monkeypatch.setattr(checkpointer, "get_checkpointer", AsyncMock(return_value=failed))
    monkeypatch.setattr(store, "get_store", AsyncMock(return_value=ready))
    result = await health.health_detail()
    assert result["status"] == "degraded"
    assert result["components"]["checkpointer"] == "unavailable"
    assert result["components"]["store"] == "ready"
