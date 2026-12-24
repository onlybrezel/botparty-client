"""What every hardware adapter has in common."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from ..config import RobotConfig
from ..safety import CommandPermit
from .common import canonical_command, is_movement


class HardwareError(RuntimeError):
    """The hardware cannot be used. The text is meant for the user."""


class BaseHardware:
    """Movement commands switch the motors on and return.

    The client repeats the command while the button is held and calls the stop when it is
    released or when no fresh command arrives.
    """

    profile_name = "none"
    supported_commands: tuple[str, ...] = ("forward", "backward", "left", "right", "stop")

    def __init__(self, config: RobotConfig) -> None:
        self.config = config
        self.options = config.hardware.options
        self.log = logging.getLogger(f"botparty.hardware.{self.profile_name}")
        self.context: dict[str, Any] = {}
        self._worker = threading.local()
        self._close_lock = threading.Lock()
        self._closed = False

    def start(self) -> None:
        self.setup()
        self.emergency_stop()

    def execute(
        self,
        permit: CommandPermit,
        command: str,
        value: Any = None,
        context: dict[str, Any] | None = None,
    ) -> None:
        permit.ensure_active()
        if not self.supports_command(command):
            raise ValueError(f"unsupported hardware command: {canonical_command(command)}")
        self.context = dict(context or {})
        self._worker.permit = permit
        try:
            self.on_command(command, value)
        finally:
            self._worker.permit = None
            try:
                permit.ensure_active()
            except Exception:
                # The stop came while the command was still switching something on.
                self.emergency_stop()
                raise

    def sleep(self, seconds: float) -> None:
        """Wait, but give up at once when the robot is stopped."""
        permit: CommandPermit | None = getattr(self._worker, "permit", None)
        if permit is None:
            time.sleep(max(0.0, seconds))
        else:
            permit.wait(seconds)

    def supports_command(self, command: str) -> bool:
        return canonical_command(command) in self.supported_commands

    def is_motion_command(self, command: str) -> bool:
        return is_movement(command)

    def apply_emergency_stop(self) -> None:
        try:
            self.emergency_stop()
        except Exception as exc:
            self.log.error("The motors could not be stopped: %s", exc)
            raise

    def reset_stop(self) -> None:
        """Called when the owner allows driving again."""

    def close(self) -> None:
        with self._close_lock:
            if self._closed:
                return
            self._closed = True
            try:
                self.apply_emergency_stop()
            finally:
                self.release()

    # --- for the adapters ---

    def setup(self) -> None:
        """Open the device."""

    def on_command(self, command: str, value: Any = None) -> None:
        raise NotImplementedError

    def emergency_stop(self) -> None:
        raise NotImplementedError

    def release(self) -> None:
        """Close the device."""


class LoggingHardware(BaseHardware):
    """No motors: every command is only written to the log."""

    def supports_command(self, command: str) -> bool:
        return True

    def on_command(self, command: str, value: Any = None) -> None:
        self.log.info("command=%s value=%s", command, value)

    def emergency_stop(self) -> None:
        self.log.debug("stop")
