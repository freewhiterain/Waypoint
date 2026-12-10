"""
健康检查 API
"""
import asyncio

from fastapi import APIRouter

router = APIRouter(prefix="/health", tags=["健康检查"])


@router.get("")
async def health_check():
    """基础健康检查"""
    return {"status": "healthy", "service": "LangGraph Travel Planner"}


@router.get("/detail")
async def health_detail():
    """详细健康检查"""
    from sqlalchemy import text

    from app.config import settings
    from app.core.checkpointer import get_checkpointer
    from app.core.store import get_store
    from app.models.base import async_session_maker

    status = {"database": "unknown", "redis": "not_configured", "checkpointer": "unknown", "store": "unknown"}

    async def database_ping():
        async with async_session_maker() as session:
            await session.execute(text("SELECT 1"))

    try:
        await asyncio.wait_for(database_ping(), timeout=2.0)
        status["database"] = "ready"
    except Exception:
        status["database"] = "unavailable"

    if settings.redis_host:
        client = None
        try:
            import redis.asyncio as redis

            client = redis.from_url(settings.redis_url, socket_timeout=2, socket_connect_timeout=2)
            await asyncio.wait_for(client.ping(), timeout=2.0)
            status["redis"] = "ready"
        except Exception:
            status["redis"] = "unavailable"
        finally:
            if client is not None:
                try:
                    close = getattr(client, "aclose", None) or getattr(client, "close", None)
                    if close is not None:
                        await asyncio.wait_for(close(), timeout=2.0)
                except Exception:
                    pass

    try:
        await get_checkpointer()
        status["checkpointer"] = "ready"
    except Exception as e:
        status["checkpointer"] = f"error: {e}"

    try:
        await get_store()
        status["store"] = "ready"
    except Exception as e:
        status["store"] = f"error: {e}"

    all_ready = all(status[key] == "ready" for key in ("database", "checkpointer", "store")) and status["redis"] != "unavailable"
    return {"status": "healthy" if all_ready else "degraded", "components": status}
