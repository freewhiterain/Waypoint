"""Production credentials belong to an authenticated account, never to the process."""
import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.config import Settings, model_scope, settings


def protected(**extra):
    return Settings(
        _env_file=None, APP_ENV="production", LLM_API_KEY="text", EMBEDDING_API_KEY="vector",
        AMAP_API_KEY="map", TAVILY_API_KEY="web", DEEPSEEK_SEARCH_API_KEY="search", **extra,
    )


def keys(s):
    return (s.effective_llm_key, s.effective_embedding_key, s.effective_amap_key,
            s.effective_tavily_key, s.effective_search_key)


def test_no_owner_or_unknown_account_never_inherits_server_secrets():
    owner = uuid4()
    public = protected()
    personal = protected(MODEL_OWNER_ID=owner, OWNER_LLM_KEY="personal")
    assert not any(keys(personal))
    with model_scope(uuid4()):
        assert not any(keys(personal))
    with model_scope(owner):
        assert not any(keys(public))
        assert keys(personal) == ("personal", "vector", "map", "web", "search")
    assert not any(keys(personal))


@pytest.mark.asyncio
async def test_concurrent_streams_and_cancellation_do_not_transfer_access():
    owner = uuid4()
    s = protected(MODEL_OWNER_ID=owner)

    async def stream(uid):
        with model_scope(uid):
            await asyncio.sleep(0)
            return await asyncio.to_thread(keys, s)

    a, b = await asyncio.gather(stream(owner), stream(uuid4()))
    assert all(a) and not any(b)
    with pytest.raises(asyncio.CancelledError), model_scope(owner):
        raise asyncio.CancelledError()
    assert not any(keys(s))


def test_registry_and_retriever_are_partitioned(monkeypatch):
    from app.agents import factory
    from app.rag.local_knowledge import get_local_knowledge_service
    from app.core.llm import get_llm

    owner = uuid4()
    monkeypatch.setattr(settings, "model_owner_id", owner)
    monkeypatch.setattr(settings, "llm_api_key", "secret")
    monkeypatch.setattr(factory, "create_planning_registry", lambda: ("owner", None))
    state = SimpleNamespace(planning_registry="free", planning_fallback_reason="offline")
    with model_scope(owner):
        private = get_local_knowledge_service()
        assert factory.request_registry(state) == ("owner", None)
    with model_scope(uuid4()):
        assert get_local_knowledge_service() is not private
        assert factory.request_registry(state) == ("free", "offline")
        with pytest.raises(RuntimeError, match="当前账号"):
            get_llm()
