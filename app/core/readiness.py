"""Read-only probes for the persistence adapters used during planning."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

_Provider = Callable[[], Awaitable[Any]]
_NAMESPACE = "__waypoint_readiness__"


async def _check(provider: _Provider, operation: str, timeout: float) -> str:
    try:
        async with asyncio.timeout(timeout):
            adapter = await provider()
            if operation == "checkpointer":
                await adapter.aget_tuple({"configurable": {"thread_id": _NAMESPACE}})
            else:
                await adapter.aget((_NAMESPACE,), "probe", refresh_ttl=False)
    except Exception:
        # A failing dependency must not leak a driver error or hide a healthy peer.
        return "unavailable"
    return "ready"


async def persistence_readiness(
    get_checkpointer: _Provider,
    get_store: _Provider,
    *,
    timeout: float = 1.5,
) -> dict[str, str]:
    """Exercise both lazy pools in parallel, including acquisition in the deadline."""
    probes = {"checkpointer": get_checkpointer, "store": get_store}
    states = await asyncio.gather(
        *(_check(provider, key, timeout) for key, provider in probes.items())
    )
    return dict(zip(probes, states, strict=True))
