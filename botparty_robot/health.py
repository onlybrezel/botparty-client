"""Local status page on http://127.0.0.1:9100/health."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable
from typing import Any

from aiohttp import web

logger = logging.getLogger("botparty.health")


def health_port() -> int:
    """BOTPARTY_HEALTH_PORT changes the port, 0 turns the page off."""

    try:
        return int(os.getenv("BOTPARTY_HEALTH_PORT", "9100"))
    except ValueError:
        return 9100


async def serve_health(status: Callable[[], dict[str, Any]]) -> None:
    port = health_port()
    if port == 0:
        return

    async def answer(_request: web.Request) -> web.Response:
        return web.json_response(status())

    app = web.Application()
    app.router.add_get("/health", answer)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", port).start()
        logger.info("Status page: http://127.0.0.1:%d/health", port)
        await asyncio.Event().wait()
    except (OSError, OverflowError) as exc:
        logger.warning("The local status page is not available: %s", exc)
    finally:
        await runner.cleanup()
