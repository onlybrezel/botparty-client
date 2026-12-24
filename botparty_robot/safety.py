"""Stops running hardware commands and keeps an emergency stop in force."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import TypeVar

_T = TypeVar("_T")


class SafetyLatchedError(RuntimeError):
    """Raised when a command wants to run while the robot is stopped."""


class HardwareCommandCancelled(RuntimeError):
    """Raised inside a running command once the robot was stopped."""


class CommandPermit:
    """Lets one hardware command run until the next stop."""

    def __init__(self, cancelled: threading.Event) -> None:
        self._cancelled = cancelled

    def ensure_active(self) -> None:
        if self._cancelled.is_set():
            raise HardwareCommandCancelled("the robot was stopped")

    def wait(self, seconds: float) -> None:
        """Sleep, but wake up at once when the robot is stopped."""

        self._cancelled.wait(max(0.0, seconds))
        self.ensure_active()

    def run_guarded(self, operation: Callable[[], _T]) -> _T:
        """Run one actuator write.

        A stop never waits for a slow write. If one arrives in between, the second check
        reports it and the control loop stops the motors again.
        """

        self.ensure_active()
        result = operation()
        self.ensure_active()
        return result


class SafetyController:
    """Every stop cancels running commands; only an emergency stop stays in force."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cancelled = threading.Event()
        self._stopped = False
        self._emergency = False

    @property
    def stopped(self) -> bool:
        return self._stopped

    @property
    def emergency(self) -> bool:
        return self._emergency

    def issue_permit(self) -> CommandPermit:
        with self._lock:
            if self._stopped:
                raise SafetyLatchedError("the robot is stopped")
            return CommandPermit(self._cancelled)

    def stop(self, *, emergency: bool = False) -> None:
        with self._lock:
            self._stopped = True
            self._emergency = self._emergency or emergency
            self._cancelled.set()

    def rearm(self) -> None:
        """Allow commands again after a normal stop. Does nothing during an emergency stop."""

        with self._lock:
            if self._stopped and not self._emergency:
                self._stopped = False
                self._cancelled = threading.Event()

    def reset(self) -> None:
        """Release the emergency stop."""

        with self._lock:
            self._emergency = False
        self.rearm()
