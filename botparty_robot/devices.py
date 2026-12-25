"""Everything setup and check need from the computer: devices, test runs and the service."""

from __future__ import annotations

import contextlib
import fcntl
import re
import shutil
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from .audio import DeviceKind, list_alsa_devices, sound_device_exists
from .camera import has_pi_camera, list_cameras
from .config import RobotConfig
from .hardware.serial import usb_ports
from .process_group import run_program

SERVICE = "botparty-robot"
UNIT = f"{SERVICE}.service"
I2C_BUS = Path("/dev/i2c-1")
I2C_SLAVE = 0x0703


@dataclass(frozen=True, slots=True)
class Device:
    value: str
    label: str


@dataclass(frozen=True, slots=True)
class ServiceState:
    """online, rejected (wrong code), offline (server not reached), starting or stopped"""

    state: Literal["online", "rejected", "offline", "starting", "stopped"]
    detail: str = ""
    motors: str = ""  # why the motors did not start


def _output(*command: str) -> str:
    return run_program(*command, timeout=10).stdout


def _succeeds(*command: str, timeout: float = 10) -> bool:
    return run_program(*command, timeout=timeout).returncode == 0


def read_service_state(active: str, status: str, log: str) -> ServiceState:
    """Translate what systemd and the log know; the client reports its status there."""

    # The message of a log line, without time, level and module.
    errors = re.findall(r"\[ERROR\] [\w.]+: (.*)", log)
    start = r"The motors (?:are ready|could not be started: (.*))"
    motors = ["", *re.findall(start, log)][-1]

    if active not in {"active", "activating"}:
        return ServiceState("stopped", errors[-1] if errors else "")
    if status == "Connected":
        return ServiceState("online", motors=motors)
    if "rejected the connection code" in status:
        return ServiceState("rejected", status)
    if status in {"", "Connecting"}:
        return ServiceState("starting")
    return ServiceState("offline", status)


class Computer:
    """The real devices. Tests use a stand-in with the same methods."""

    # Cameras

    def cameras(self) -> list[Device]:
        found = [Device(path, name) for path, name in list_cameras()]
        return [*found, Device("pi", "Pi camera")] if has_pi_camera() else found

    def camera_works(self, device: str) -> bool:
        if device == "pi":
            return _succeeds("rpicam-vid", "-n", "-t", "500", "-o", "/dev/null", timeout=20)
        return _succeeds(
            *("ffmpeg", "-v", "error", "-f", "v4l2", "-i", device),
            *("-frames:v", "1", "-f", "null", "-"),
            timeout=15,
        )

    def device_users(self, device: str) -> str:
        """Name the other programs that hold a device open, such as "motion, PID 812"."""

        target = str(Path(device).resolve())
        users = []
        for process in Path("/proc").glob("[0-9]*"):
            with contextlib.suppress(OSError):
                if UNIT in (process / "cgroup").read_text(encoding="utf-8"):
                    continue
                if any(str(fd.readlink()) == target for fd in (process / "fd").iterdir()):
                    name = (process / "comm").read_text(encoding="utf-8").strip()
                    users.append(f"{name}, PID {process.name}")
        return "; ".join(users)

    # Motors

    def serial_ports(self) -> list[str]:
        return usb_ports()

    def i2c_enabled(self) -> bool:
        return I2C_BUS.exists()

    def enable_i2c(self) -> bool:
        if shutil.which("raspi-config") is None:
            return False
        return _succeeds("raspi-config", "nonint", "do_i2c", "0", timeout=60) and I2C_BUS.exists()

    def i2c_answers(self, address: int) -> bool:
        try:
            with I2C_BUS.open("r+b", buffering=0) as bus:
                fcntl.ioctl(bus, I2C_SLAVE, address)
                bus.read(1)
        except OSError:
            return False
        return True

    @contextlib.contextmanager
    def motors(self, config: RobotConfig) -> Iterator[Motors]:
        from .hardware import create_hardware

        adapter = create_hardware(config)
        try:
            yield Motors(adapter)
        finally:
            adapter.close()

    # Sound

    def sound_devices(self, kind: DeviceKind) -> list[Device]:
        found = {device.card_id: device.name for device in list_alsa_devices(kind)}
        return [Device(card_id, name) for card_id, name in found.items()]

    def has_sound_device(self, name: str, kind: DeviceKind) -> bool:
        return sound_device_exists(name, kind)

    def speak(self, config: RobotConfig, text: str) -> None:
        from .speech import Speech

        Speech(config).run_say(text)

    # Service

    def has_service(self) -> bool:
        return _succeeds("systemctl", "cat", SERVICE)

    def service_running(self) -> bool:
        return _succeeds("systemctl", "is-active", "-q", SERVICE)

    def stop_service(self) -> None:
        _succeeds("systemctl", "stop", SERVICE, timeout=60)

    def start_service(self) -> bool:
        _succeeds("systemctl", "reset-failed", SERVICE)
        return _succeeds("systemctl", "enable", "-q", SERVICE, timeout=30) and _succeeds(
            "systemctl", "restart", SERVICE, timeout=60
        )

    def service_state(self) -> ServiceState:
        shown = _output(
            *("systemctl", "show", SERVICE),
            *("-p", "ActiveState", "-p", "StatusText", "-p", "InvocationID"),
        )
        values = dict(line.split("=", 1) for line in shown.splitlines() if "=" in line)
        log = ""
        if invocation := values.get("InvocationID"):
            log = _output("journalctl", f"_SYSTEMD_INVOCATION_ID={invocation}", "-o", "cat")
        return read_service_state(values.get("ActiveState", ""), values.get("StatusText", ""), log)

    def service_log(self) -> str:
        return _output(
            *("journalctl", "-u", SERVICE, "-n", "500"),
            *("-o", "short-iso", "--no-hostname", "--no-pager"),
        )

    def wait_until_online(self, seconds: float = 60) -> ServiceState:
        deadline = time.monotonic() + seconds
        while True:
            state = self.service_state()
            if state.state in {"online", "rejected"} or time.monotonic() >= deadline:
                return state
            time.sleep(1)


class Motors:
    """Short test movements with the same adapter the robot uses."""

    def __init__(self, adapter: Any) -> None:
        self._adapter = adapter

    def move(self, command: str, seconds: float = 0.7) -> None:
        from .safety import SafetyController

        started = time.monotonic()
        try:
            self._adapter.execute(SafetyController().issue_permit(), command)
            time.sleep(max(0.0, seconds - (time.monotonic() - started)))
        finally:
            self._adapter.emergency_stop()
