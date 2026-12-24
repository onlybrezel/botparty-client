"""Shared BotParty client constants, state helpers, and small utilities."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any, Protocol

from .config import RobotConfig
from .protocol import ControlCommand
from .video.base import BaseVideoProfile

logger = logging.getLogger("botparty.client")
_SUPPRESS_LIVEKIT_NOISE_UNTIL = 0.0

GATEWAY_RECOVERY_RESTART_THRESHOLD_SEC = 25.0


class MediaManager(Protocol):
    video_profile: BaseVideoProfile

    @property
    def frame_count(self) -> int: ...

    @property
    def video_track_published(self) -> bool: ...

    @property
    def audio_task(self) -> asyncio.Task[None] | None: ...

    async def run(
        self,
        room: Any,
        target_bitrate_kbps: int | None,
        running_fn: Callable[[], bool],
        connected_fn: Callable[[], bool],
    ) -> None: ...

    def restart_audio(
        self,
        room: Any,
        running_fn: Callable[[], bool],
    ) -> asyncio.Task[None] | None: ...


def suppress_livekit_reconnect_noise(duration_sec: float) -> None:
    global _SUPPRESS_LIVEKIT_NOISE_UNTIL
    _SUPPRESS_LIVEKIT_NOISE_UNTIL = max(
        _SUPPRESS_LIVEKIT_NOISE_UNTIL,
        time.time() + max(1.0, duration_sec),
    )


def should_emit_runtime_log(record: logging.LogRecord) -> bool:
    if time.time() >= _SUPPRESS_LIVEKIT_NOISE_UNTIL:
        return True

    logger_name = record.name or ""
    if logger_name.startswith("livekit"):
        return False

    message = record.getMessage()
    return not (
        logger_name == "root"
        and ("error running user callback for local_track_" in message or "KeyError:" in message)
    )


@dataclass
class WatchdogStats:
    """Counters shown on the local health page."""

    reconnect_attempts: int = 0
    camera_task_restarts: int = 0
    control_disconnects: int = 0
    last_control_disconnect_reason: str | None = None


@dataclass
class CameraRuntime:
    camera_id: str
    label: str
    role: str
    publish_mode: str
    config: RobotConfig
    video_profile: Any
    manager: MediaManager
    include_audio: bool = False
    task: asyncio.Task[None] | None = None
    restart_count: int = 0
    started_at_monotonic: float = 0.0
    last_frame_at_monotonic: float = 0.0
    last_frame_count: int = 0
    state: str = "stopped"
    last_error: str | None = None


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
