"""Motors and other hardware."""

from __future__ import annotations

import os
import tempfile

from ..config import RobotConfig
from .base import BaseHardware, HardwareError, LoggingHardware


def create_hardware(config: RobotConfig) -> BaseHardware:
    """Open the configured hardware with the motors stopped, or raise HardwareError."""
    # The GPIO library writes a small file into the current folder unless told otherwise.
    os.environ.setdefault("LG_WD", tempfile.gettempdir())
    kind = config.hardware.type
    adapter: BaseHardware
    try:
        if kind == "l298n":
            from .l298n import HardwareAdapter as L298N

            adapter = L298N(config)
        elif kind == "serial":
            from .serial import HardwareAdapter as Serial

            adapter = Serial(config)
        elif kind == "motor_hat":
            from .motor_hat import HardwareAdapter as MotorHat

            adapter = MotorHat(config)
        elif kind == "custom":
            from .custom import HardwareAdapter as Custom

            adapter = Custom(config)
        else:
            adapter = LoggingHardware(config)
        adapter.start()
    except HardwareError:
        raise
    except Exception as exc:
        raise HardwareError(f"The hardware ({kind}) could not start: {exc}") from exc
    return adapter


__all__ = ["BaseHardware", "HardwareError", "LoggingHardware", "create_hardware"]
