"""/health 路由必须真的挂上。

app/api/v1/health.py 一直完整实现着 /health 和 /health/detail，但
app/main.py 从未 include_router 它，两个端点在线上一律 404——而
docs/superpowers/specs/2026-07-24-layered-user-memory-design.md:25
明确把 /health/detail 记作"在用"的基础设施。
"""

import pytest


def test_health_routes_are_registered_on_the_app():
    """不启动 lifespan，只检查路由表，避免依赖数据库和 MCP。"""
    from app.main import app

    paths = {route.path for route in app.routes}

    assert "/api/v1/health" in paths
    assert "/api/v1/health/detail" in paths


@pytest.mark.asyncio
async def test_basic_health_check_responds_without_external_dependencies():
    """基础健康检查不得触碰 checkpointer/store，否则无法用于存活探针。"""
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


@pytest.mark.asyncio
async def test_health_detail_runs_database_and_redis_probes(monkeypatch):
    import sys
    import types

    from app.api.v1 import health
    from app.config import settings
    import app.core.checkpointer as checkpointer
    import app.core.store as store
    import app.models.base as database

    statements = []
    calls = []

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def execute(self, statement):
            statements.append(str(statement))

    class FakeRedis:
        async def ping(self):
            calls.append("PING")
            return True

        async def aclose(self):
            calls.append("CLOSE")

    redis_asyncio = types.ModuleType("redis.asyncio")
    redis_asyncio.from_url = lambda url, **kwargs: FakeRedis()
    redis_package = types.ModuleType("redis")
    redis_package.asyncio = redis_asyncio
    monkeypatch.setitem(sys.modules, "redis", redis_package)
    monkeypatch.setitem(sys.modules, "redis.asyncio", redis_asyncio)
    monkeypatch.setattr(database, "async_session_maker", lambda: FakeSession())
    monkeypatch.setattr(settings, "redis_host", "redis.example")
    monkeypatch.setattr(checkpointer, "get_checkpointer", _ready)
    monkeypatch.setattr(store, "get_store", _ready)

    result = await health.health_detail()

    assert statements == ["SELECT 1"]
    assert calls == ["PING", "CLOSE"]
    assert result == {
        "status": "healthy",
        "components": {"database": "ready", "redis": "ready", "checkpointer": "ready", "store": "ready"},
    }


@pytest.mark.asyncio
async def test_health_detail_reports_database_failure_and_unconfigured_redis(monkeypatch):
    from app.api.v1 import health
    from app.config import settings
    import app.core.checkpointer as checkpointer
    import app.core.store as store
    import app.models.base as database

    def unavailable_session():
        raise ConnectionError("database unavailable")

    monkeypatch.setattr(database, "async_session_maker", unavailable_session)
    monkeypatch.setattr(settings, "redis_host", "")
    monkeypatch.setattr(checkpointer, "get_checkpointer", _ready)
    monkeypatch.setattr(store, "get_store", _ready)

    result = await health.health_detail()

    assert result["status"] == "degraded"
    assert result["components"]["database"] == "unavailable"
    assert result["components"]["redis"] == "not_configured"


async def _ready():
    """An available adapter may return no item at the reserved probe key."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    return SimpleNamespace(
        aget_tuple=AsyncMock(return_value=None),
        aget=AsyncMock(return_value=None),
    )
