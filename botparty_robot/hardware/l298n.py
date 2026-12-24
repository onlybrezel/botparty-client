"""L298N motor driver (and others with two direction pins per motor side)."""

from __future__ import annotations

from typing import Any

from .base import BaseHardware, HardwareError
from .common import canonical_command

# (IN1, IN2) of the left side, (IN3, IN4) of the right side
DIRECTIONS = {
    "forward": ((1, 0), (1, 0)),
    "backward": ((0, 1), (0, 1)),
    "left": ((0, 1), (1, 0)),
    "right": ((1, 0), (0, 1)),
}


class HardwareAdapter(BaseHardware):
    profile_name = "l298n"
    gpio: Any = None

    def setup(self) -> None:
        try:
            import RPi.GPIO as GPIO
        except (ImportError, RuntimeError):
            raise HardwareError(
                "The GPIO library is missing. Run: sudo apt install python3-rpi-lgpio"
            ) from None
        self.pins = [*self.options["left"], *self.options["right"]]
        GPIO.setwarnings(False)
        GPIO.setmode(GPIO.BCM)
        GPIO.setup(self.pins, GPIO.OUT, initial=GPIO.LOW)
        self.gpio = GPIO

    def on_command(self, command: str, value: Any = None) -> None:
        name = canonical_command(command)
        if name == "stop":
            self.emergency_stop()
            return
        left, right = DIRECTIONS[name]
        states = list(zip(self.pins, (*left, *right), strict=True))
        # Low pins first, so that a side never has both pins high.
        for pin, state in sorted(states, key=lambda item: item[1]):
            self.gpio.output(pin, state)

    def emergency_stop(self) -> None:
        self.gpio.output(self.pins, 0)

    def release(self) -> None:
        self.gpio.cleanup(self.pins)
