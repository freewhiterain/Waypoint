"""Meter public text calls at the HTTP boundary, including retries and streaming."""

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from uuid import UUID

import httpx

from app import budget

MARKER = "trial-only-no-credentials"
_current: ContextVar[budget.Trial | None] = ContextVar("trial", default=None)
logger = logging.getLogger(__name__)


def sponsored(uid: UUID | None) -> bool:
    trial = _current.get()
    return trial is not None and trial.uid == str(uid)


def configured() -> bool:
    return os.getenv("GUARD_PUBLIC_AI") == "1" and all(
        os.getenv("GUARD_" + key, "").strip() for key in ("TEXT_KEY", "ENDPOINT", "TARIFF_JSON")
    )


@asynccontextmanager
async def scope(uid: UUID | str, task: str | None) -> AsyncIterator[None]:
    trial = None
    if task and configured():
        try:
            trial = await asyncio.to_thread(budget.lookup, str(UUID(str(uid))), str(UUID(str(task))))
        except (budget.Unavailable, ValueError):
            logger.warning("Trial ledger or task unavailable, using local mode")
    token = _current.set(trial)
    try:
        yield
    finally:
        _current.reset(token)


@dataclass(frozen=True)
class Tariff:
    context: int
    output: int
    input_rate: int
    output_rate: int

    @classmethod
    def for_model(cls, model):
        try:
            raw = json.loads(os.environ["GUARD_TARIFF_JSON"])[model]
            if (
                not isinstance(raw, list)
                or len(raw) != 4
                or not all(type(i) is int and 0 < i <= 100_000_000 for i in raw)
            ):
                raise ValueError
            return cls(*raw)
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise budget.Unavailable("该模型没有有效的体验价格配置") from exc

    def cost(self, inputs: int, outputs: int) -> int:
        # Rates are milli-yuan per million tokens. Always round up.
        return (inputs * self.input_rate + outputs * self.output_rate + 999) // 1000

    def actual(self, row: bytes) -> int | None:
        try:
            info = json.loads(row)["usage"]
            a, b = info["prompt_tokens"], info["completion_tokens"]
            if type(a) is int and type(b) is int and 0 < a <= 100_000_000 and 0 <= b <= 100_000_000:
                return self.cost(a, b)
        except (KeyError, ValueError, TypeError, RecursionError):
            pass
        return None


class MeasuredStream(httpx.AsyncByteStream):
    """Forward every chunk immediately. Incomplete usage never releases credit."""

    def __init__(self, response, charge, tariff, sse):
        self.response = response
        self.charge = charge
        self.tariff = tariff
        self.sse = sse
        self.amount = None
        self.closed = False

    async def __aiter__(self):
        buf = bytearray()
        amount = None
        measure = self.response.is_success
        try:
            async for part in self.response.aiter_bytes():
                if measure:
                    buf.extend(part)
                    if self.sse:
                        while b"\n" in buf:
                            line, _, buf = buf.partition(b"\n")
                            if line.startswith(b"data:"):
                                amount = self.tariff.actual(line[5:].strip()) or amount
                    if len(buf) > 1024 * 1024:
                        measure = False
                        buf.clear()
                yield part
            if measure:
                self.amount = amount if self.sse else self.tariff.actual(buf)
        finally:
            await self.aclose()

    async def aclose(self):
        if not self.closed:
            self.closed = True
            try:
                await self.response.aclose()
            finally:
                await finish(self.charge, self.amount)


async def finish(charge, amount):
    try:
        await asyncio.shield(asyncio.to_thread(budget.settle, charge, amount))
    except budget.Unavailable:
        logger.error("Unable to reconcile trial usage, leaving full reservation in place")


def authorized_request(request: httpx.Request):
    target = os.environ["GUARD_ENDPOINT"].rstrip("/") + "/chat/completions"
    if (
        request.method != "POST"
        or request.url.scheme != "https"
        or request.url.userinfo
        or request.url.query
        or request.url.fragment
        or request.url != httpx.URL(target)
    ):
        raise budget.Unavailable("体验模型地址不匹配")
    body = json.loads(request.content)
    tariff = Tariff.for_model(body.get("model"))
    field = "max_completion_tokens" if "max_completion_tokens" in body else "max_tokens"
    cap = body.get(field, tariff.output)
    if type(cap) is not int or cap < 1 or body.get("n", 1) != 1:
        raise budget.Unavailable("无效的输出上限")
    body.pop("max_tokens", None)
    body[field] = min(tariff.output, cap)
    sse = bool(body.get("stream"))
    if sse:
        body["stream_options"] = {"include_usage": True}
    # Rebuild rather than mutating the caller's request or forwarding user headers.
    upstream = httpx.Request(
        "POST",
        target,
        json=body,
        headers={
            "Authorization": "Bearer " + os.environ["GUARD_TEXT_KEY"],
            "Accept-Encoding": "identity",
        },
        extensions={"timeout": request.extensions.get("timeout", {})},
    )
    return upstream, tariff, sse, tariff.cost(tariff.context, body[field])


class TrialTransport(httpx.AsyncBaseTransport):
    def __init__(self, inner=None):
        self.inner = inner or httpx.AsyncHTTPTransport(trust_env=False, retries=0)

    async def handle_async_request(self, request):
        if request.headers.get("authorization") != "Bearer " + MARKER:
            return await self.inner.handle_async_request(request)
        trial = _current.get()
        if trial is None or not configured():
            raise budget.Unavailable("体验服务未开启")
        await request.aread()
        upstream, tariff, sse, maximum = authorized_request(request)
        charge = await asyncio.to_thread(budget.reserve, trial, maximum)
        try:
            response = await self.inner.handle_async_request(upstream)
        except BaseException:
            await finish(charge, None)
            raise
        headers = {"content-type": response.headers.get("content-type", "application/json")}
        # No redirects or upstream request references leave this transport.
        return httpx.Response(
            502 if response.is_redirect else response.status_code,
            headers=headers,
            stream=MeasuredStream(response, charge, tariff, sse),
        )

    async def aclose(self):
        await self.inner.aclose()
