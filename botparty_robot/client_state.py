"""Shared BotParty client constants, state helpers, and small utilities."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from dataclasses import dataclass
from typing import Any

from .protocol import ControlCommand

logger = logging.getLogger("botparty.client")


@dataclass(slots=True)
class QueuedHardwareCommand:
    command: ControlCommand
    received_at: float
    # Drive commands are numbered; None marks everything else (lights, horn, sliders).
    motion_id: int | None = None


_background_tasks: set[asyncio.Task[Any]] = set()


def run_in_background(work: Coroutine[Any, Any, Any], name: str) -> asyncio.Task[Any]:
    """Start a task, keep it alive until it is done and log it if it fails."""

    task = asyncio.create_task(work, name=name)
    _background_tasks.add(task)

    def finished(done: asyncio.Task[Any]) -> None:
        _background_tasks.discard(done)
        if not done.cancelled() and (error := done.exception()) is not None:
            logger.warning("%s failed: %s", name, error)

    task.add_done_callback(finished)
    return task
