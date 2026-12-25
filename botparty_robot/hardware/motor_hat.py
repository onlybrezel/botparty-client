"""Adafruit Motor HAT and its copies (PCA9685 chip on I2C)."""

from __future__ import annotations

import time
from typing import Any

from .base import BaseHardware, HardwareError
from .common import canonical_command

# motor number: (speed channel, forward channel, backward channel), as in Adafruit's MotorKit
CHANNELS = {1: (8, 9, 10), 2: (13, 11, 12), 3: (2, 3, 4), 4: (7, 5, 6)}
DIRECTIONS = {"forward": (1, 1), "backward": (-1, -1), "left": (-1, 1), "right": (1, -1)}

MODE1, FIRST_CHANNEL, ALL_OFF, PRESCALE = 0x00, 0x06, 0xFD, 0xFE
FULL = 4096


class HardwareAdapter(BaseHardware):
    profile_name = "motor_hat"
    supported_commands = (*BaseHardware.supported_commands, "speed")
    bus: Any = None
    slider: int | None = None  # percent, from a slider with the command "speed"

    def setup(self) -> None:
        try:
            from smbus2 import SMBus
        except ImportError:
            raise HardwareError(
                "The I2C library is missing. Run the BotParty install command again."
            ) from None
        self.address = self.options["address"]
        try:
            self.bus = SMBus(1)
        except FileNotFoundError:
            raise HardwareError(
                "I2C is disabled. Run: sudo raspi-config > Interface Options > I2C, then reboot."
            ) from None
        except PermissionError:
            raise HardwareError(
                "No permission for I2C. Fix: sudo usermod -aG i2c botparty, then reboot."
            ) from None
        try:
            self._write(ALL_OFF, 0x10)
            self._write(MODE1, 0x10)  # sleep, only then the frequency can be set
            self._write(PRESCALE, 3)  # about 1600 Hz
            self._write(MODE1, 0x20)  # awake, registers count up by themselves
            time.sleep(0.005)
        except OSError:
            self.bus.close()
            raise HardwareError(
                f"No Motor HAT at address 0x{self.address:02x}. Check that it sits firmly on "
                "the pins and has power."
            ) from None

    def _write(self, register: int, value: int) -> None:
        self.bus.write_byte_data(self.address, register, value)

    def _channel(self, channel: int, level: int) -> None:
        """level: 0 is off, FULL is always on."""
        on, off = (FULL, 0) if level >= FULL else (0, level or FULL)
        data = [on & 0xFF, on >> 8, off & 0xFF, off >> 8]
        self.bus.write_i2c_block_data(self.address, FIRST_CHANNEL + 4 * channel, data)

    def _motor(self, number: int, direction: int, percent: int) -> None:
        speed, forward, backward = CHANNELS[number]
        self._channel(backward if direction > 0 else forward, 0)
        self._channel(forward if direction > 0 else backward, FULL)
        self._channel(speed, FULL * percent // 100)

    def on_command(self, command: str, value: Any = None) -> None:
        name = canonical_command(command)
        if name == "stop":
            self.emergency_stop()
            return
        if name == "speed":
            self.slider = max(1, min(100, round(float(value))))
            return
        percent = self.options["speed"] if self.slider is None else self.slider
        if name in {"left", "right"}:  # keeps its share of the speed
            share = self.options["turn_speed"] / self.options["speed"]
            percent = max(1, min(100, round(percent * share)))
        for side, direction in zip(("left_motors", "right_motors"), DIRECTIONS[name], strict=True):
            for number in self.options[side]:
                self._motor(number, direction, percent)

    def emergency_stop(self) -> None:
        self._write(ALL_OFF, 0x10)

    def release(self) -> None:
        self.bus.close()
