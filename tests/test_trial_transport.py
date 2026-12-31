import json
from uuid import uuid4

import httpx
import pytest

from app import budget, trial_transport as meter


@pytest.fixture
def account(tmp_path, monkeypatch):
    monkeypatch.setenv("GUARD_DIR", str(tmp_path))
    monkeypatch.setenv("GUARD_PUBLIC_AI", "1")
    monkeypatch.setenv("GUARD_TEXT_KEY", "fake-upstream")
    monkeypatch.setenv("GUARD_ENDPOINT", "https://test.invalid/v1")
    monkeypatch.setenv("GUARD_TARIFF_JSON", '{"demo":[40000,1000,1000,3000]}')
    budget.initialize()
    uid = uuid4()
    with budget.transaction() as (db, now):
        db.execute(
            "INSERT INTO tickets VALUES(?,?,NULL,?,?,0,3000000,5,?)",
            (str(uid), budget.SITE, str(uid), now + 1000, now),
        )
    return uid


def client(handler):
    return httpx.AsyncClient(
        transport=meter.TrialTransport(httpx.MockTransport(handler)),
        headers={"Authorization": "Bearer " + meter.MARKER},
        base_url="https://test.invalid/v1/",
    )


def charges():
    with budget.transaction() as (db, _):
        return [tuple(row) for row in db.execute("SELECT amount,status FROM charges")]


@pytest.mark.asyncio
async def test_bill_each_retry_without_exposing_key(account):
    def endpoint(request):
        assert request.headers["authorization"] == "Bearer fake-upstream"
        assert json.loads(request.content)["max_tokens"] == 1000
        assert charges()[-1] == (43000, "held")
        return httpx.Response(200, json={"usage": {"prompt_tokens": 100, "completion_tokens": 5}})

    async with client(endpoint) as api, meter.scope(account, str(uuid4())):
        assert meter.sponsored(account)
        for _ in range(2):
            result = await api.post("chat/completions", json={"model": "demo", "max_tokens": 5000})
            assert "fake-upstream" not in result.request.headers["authorization"]
    assert not meter.sponsored(account)
    assert charges() == [(115, "final")] * 2


class Chunks(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield b'data: {"choices":[]}\n\n'
        yield b'data: {"usage":{"prompt_tokens":100,'
        yield b'"completion_tokens":10}}\r\n\r\ndata: [DONE]\n\n'


@pytest.mark.asyncio
async def test_streaming_and_disconnected_consumer(account):
    def endpoint(request):
        assert json.loads(request.content)["stream_options"]["include_usage"]
        return httpx.Response(200, stream=Chunks(), headers={"content-type": "text/event-stream"})

    async with client(endpoint) as api, meter.scope(account, str(uuid4())):
        opts = {"model": "demo", "stream": True}
        await api.post("chat/completions", json=opts)
        async with api.stream("POST", "chat/completions", json=opts) as response:
            async for _ in response.aiter_bytes():
                break
    assert charges() == [(130, "final"), (43000, "unknown")]


@pytest.mark.asyncio
async def test_closed_routes_and_unpriced_model(account):
    def reject(request):
        pytest.fail("provider must not be reached")

    async with client(reject) as api:
        with pytest.raises(budget.Unavailable):
            await api.post("chat/completions", json={"model": "demo"})
        async with meter.scope(account, str(uuid4())):
            for url, model in [("https://other.invalid", "demo"), ("chat/completions", "bad")]:
                with pytest.raises(budget.Unavailable):
                    await api.post(url, json={"model": model})
            with budget.transaction() as (db, _):
                db.execute("UPDATE tickets SET revoked=1")
            with pytest.raises(budget.Unavailable):
                await api.post("chat/completions", json={"model": "demo"})
    assert not charges()


@pytest.mark.asyncio
async def test_failure_or_redirect_holds_full_reservation(account):
    def endpoint(request):
        if len(charges()) == 1:
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(307, headers={"location": "https://other.invalid"})

    async with client(endpoint) as api, meter.scope(account, str(uuid4())):
        with pytest.raises(httpx.ReadTimeout):
            await api.post("chat/completions", json={"model": "demo"})
        response = await api.post("chat/completions", json={"model": "demo"})
        assert response.status_code == 502
    assert charges() == [(43000, "unknown")] * 2


@pytest.mark.asyncio
async def test_provider_factory_obeys_account_and_task(account, monkeypatch):
    def endpoint(request):
        assert request.headers["authorization"] == "Bearer fake-upstream"
        return httpx.Response(
            200,
            json={
                "id": "trial",
                "object": "chat.completion",
                "created": 1,
                "model": "demo",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "ok"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
            },
        )

    monkeypatch.setattr(httpx, "AsyncHTTPTransport", lambda **kwargs: httpx.MockTransport(endpoint))

    from app.config import model_scope, settings
    from app.core.llm import get_llm, aclose_http_clients

    monkeypatch.setattr(settings, "model_owner_id", uuid4())
    monkeypatch.setattr(settings, "llm_base_url", "https://test.invalid/v1")
    monkeypatch.setattr(settings, "llm_model", "demo")
    await aclose_http_clients()
    try:
        with model_scope(account):
            async with meter.scope(account, str(uuid4())):
                assert not settings.effective_embedding_key
                model = get_llm()
                result = await model.ainvoke("test", stream=False)
                assert result.content == "ok"
            assert not settings.effective_llm_key
    finally:
        await aclose_http_clients()
    assert charges() == [(21, "final")]



@pytest.mark.asyncio
async def test_confirmed_form_shares_the_conversation_task(account, monkeypatch):
    from types import SimpleNamespace
    from app.config import model_scope
    from app.services import trip_form

    conversation = str(uuid4())
    captured = []

    async def results(*args):
        captured.append(meter._current.get())
        yield "result"

    monkeypatch.setattr(trip_form, "tool_result_stream", results)
    record = SimpleNamespace(conversation_id=conversation)
    with model_scope(account):
        async with meter.scope(account, conversation):
            original = meter._current.get()
            assert original is not None
        stream = trip_form._scoped_result("call", None, str(account), record)
        assert [part async for part in stream] == ["result"]
        assert captured == [original]
        assert not meter.sponsored(account)
