"""Start WayPoint on loopback with an event loop compatible with async PostgreSQL."""

import asyncio
import os
import sys


def main() -> None:
    # A local trial shouldn't upload traces or expose the UI to the LAN.
    os.environ.update(
        LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false", DEBUG="false", APP_HOST="127.0.0.1"
    )
    import uvicorn

    config = uvicorn.Config(
        "app.main:app", host="127.0.0.1", port=int(os.getenv("APP_PORT", "18000")), access_log=False
    )
    # Pass the loop factory to Runner directly. A server-selected default loop
    # can override the Windows event loop policy before psycopg opens its pool.
    factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    with asyncio.Runner(loop_factory=factory) as runner:
        runner.run(uvicorn.Server(config).serve())


if __name__ == "__main__":
    main()
