"""Stand-ins shared by the control tests. The config has the shape of config.yaml."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

from botparty_robot.hardware.base import BaseHardware


def make_config(url: str = "https://botparty.live", **server: Any) -> Any:
    return SimpleNamespace(
        server=SimpleNamespace(
            **{
                "url": url,
                "claim_token": "claim-token-for-tests",
                "device_key": "d" * 64,
                "allow_insecure": True,
                **server,
            }
        ),
        hardware=SimpleNamespace(type="none", options={}),
        camera=SimpleNamespace(width=640, height=360, fps=25, bitrate=1200),
        safety=SimpleNamespace(max_run_time_ms=1_000),
    )


class FakeHardware(BaseHardware):
    """Writes down what the motors would do."""

    KNOWN = {"forward", "backward", "left", "right", "stop", "speed", "horn"}  # noqa: RUF012

    def __init__(self, config: Any = None) -> None:
        super().__init__(config or make_config())
        self.log_entries: list[Any] = []
        self.stop_error: Exception | None = None
        self.command_error: Exception | None = None
        self.release_command = threading.Event()
        self.release_command.set()
        self.command_started = threading.Event()

    def supports_command(self, command: str) -> bool:
        return command in self.KNOWN

    def on_command(self, command: str, value: Any = None) -> None:
        self.command_started.set()
        assert self.release_command.wait(5)
        if self.command_error is not None:
            raise self.command_error
        self.log_entries.append(command if value is None else (command, value))

    def emergency_stop(self) -> None:
        if self.stop_error is not None:
            raise self.stop_error
        self.log_entries.append("stop")


class FakeSpeech:
    def __init__(self, _config: Any = None) -> None:
        self.enabled = True
        self.volume = 80
        self.spoken: list[str] = []
        self.senders: list[Any] = []
        self.last_rejection_code: str | None = None

    def can_handle(self) -> bool:
        return self.enabled

    def should_speak(self, message: str, metadata: dict[str, Any] | None = None) -> bool:
        self.senders.append((metadata or {}).get("sender"))
        self.last_rejection_code = None if message else "tts_empty"
        return self.enabled and bool(message)

    def run_say(self, message: str, metadata: dict[str, Any] | None = None) -> None:
        self.spoken.append(message)

    def set_volume(self, level: int) -> None:
        self.volume = level

    def mute(self) -> None:
        self.enabled = False

    def unmute(self) -> None:
        self.enabled = True

    def cancel_active(self) -> None:
        pass


async def until(condition: Callable[[], Any], timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        await asyncio.sleep(0.005)
