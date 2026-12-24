"""Arduino or another board on USB. Every command is sent as one line of text.

line: "forward", "speed 75", "arm 10 -20" (x and y), json: {"command": "speed", "value": 75}
A matching sketch is in examples/arduino/botparty/botparty.ino.
"""

from __future__ import annotations

import json
import termios
import time
from pathlib import Path
from typing import Any

from .base import BaseHardware, HardwareError

BOOT_SECONDS = 2.0  # an Arduino restarts when its port is opened


def _text(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, dict) and set(value) == {"x", "y"}:
        return f"{_text(value['x'])} {_text(value['y'])}"
    text = value if isinstance(value, str) else json.dumps(value, separators=(",", ":"))
    return " ".join(text.split())  # one command is always one line


def usb_ports() -> list[str]:
    """USB boards only, not the Bluetooth and console ports of the Pi."""
    return [
        str(port) for kind in ("ttyACM*", "ttyUSB*") for port in sorted(Path("/dev").glob(kind))
    ]


class HardwareAdapter(BaseHardware):
    profile_name = "serial"
    port: Any = None

    def supports_command(self, command: str) -> bool:
        return True

    def setup(self) -> None:
        try:
            import serial
        except ImportError:
            raise HardwareError(
                "The serial library is missing. Run the BotParty install command again."
            ) from None
        found = usb_ports()
        device = self.options["device"]
        if device == "auto":
            if not found:
                raise HardwareError("No Arduino found. Check the USB cable (it must carry data).")
            device = found[0]
        try:
            self.port = serial.Serial(
                device, self.options["baud_rate"], timeout=0, write_timeout=1, exclusive=True
            )
        except (serial.SerialException, OSError) as exc:
            if exc.errno == 13:
                message = f"No permission for {device}. Fix: sudo usermod -aG dialout botparty"
            elif exc.errno == 2:
                message = f"Nothing on {device}. Found: {', '.join(found) or 'no board'}."
            else:
                message = f"Cannot open {device}. Is another program using it?"
            raise HardwareError(message) from None
        self.log.info("Connected to %s", device)
        time.sleep(BOOT_SECONDS)

    def _send(self, command: str, value: Any = None) -> None:
        name = _text(command)
        if self.options["payload_mode"] == "json":
            line = json.dumps({"command": name, "value": value}, separators=(",", ":"))
        else:
            line = name if value is None else f"{name} {_text(value)}"
        try:
            if self.port is None:
                raise OSError
            self.port.reset_input_buffer()  # nobody reads the answers
            self.port.write(f"{line}\n".encode())
        except (OSError, termios.error):  # also every serial.SerialException
            self._disconnect()
            raise HardwareError("The connection to the board was lost.") from None

    def _disconnect(self) -> None:
        port, self.port = self.port, None
        if port is not None:
            port.close()

    def on_command(self, command: str, value: Any = None) -> None:
        self._reconnect()
        self.sleep(0)  # the button may have been released in the meantime
        self._send(command, value)

    def _reconnect(self) -> None:
        if self.port is None:  # it was unplugged
            self.setup()

    def emergency_stop(self) -> None:
        self._reconnect()
        self._send("stop")

    def release(self) -> None:
        self._disconnect()
