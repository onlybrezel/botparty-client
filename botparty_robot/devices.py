"""Everything setup and check need from the computer: devices, test runs and the service."""

from __future__ import annotations

import contextlib
import fcntl
import re
import shutil
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from .audio import DeviceKind, list_alsa_devices
from .config import RobotConfig

SERVICE = "botparty-robot"
UNIT = f"{SERVICE}.service"
I2C_BUS = Path("/dev/i2c-1")
I2C_SLAVE = 0x0703
MOTOR_HAT_ADDRESS = 0x60
# Video nodes of the Pi that are not cameras you can open directly.
NOT_A_CAMERA = ("bcm2835-", "pispbe", "rpi-", "rpivid", "unicam", "rp1-cfe")


@dataclass(frozen=True, slots=True)
class Device:
    value: str
    label: str


@dataclass(frozen=True, slots=True)
class ServiceState:
    """online, rejected (bad token), offline (server not reached), starting or stopped"""

    state: Literal["online", "rejected", "offline", "starting", "stopped"]
    detail: str = ""


def _output(*command: str, timeout: float = 10) -> str:
    try:
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout


def _succeeds(*command: str, timeout: float) -> bool:
    try:
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def _message(line: str) -> str:
    """The sentence of a log line, without time, level and module."""

    return re.sub(r"^.*?\[[A-Z]+\] [\w.]+: ", "", line).strip()


def read_service_state(log: str, active: str) -> ServiceState:
    """Work out from the service log whether the robot reached the website."""

    state = ServiceState("starting" if active in {"active", "activating"} else "stopped")
    for line in log.splitlines():
        if "Authenticated as robot" in line or "robot is online" in line.lower():
            state = ServiceState("online")
        elif "BotParty rejected the token" in line:
            state = ServiceState("rejected")
        elif "server cannot be reached" in line or "server answered with" in line:
            state = ServiceState("offline", _message(line))
        elif "[ERROR]" in line and state.state in {"starting", "stopped"}:
            state = ServiceState(state.state, _message(line))
    if active not in {"active", "activating"} and state.state != "stopped":
        state = ServiceState("stopped", state.detail)
    return state


class Computer:
    """The real devices. Tests use a stand-in with the same methods."""

    # Cameras

    def cameras(self) -> list[Device]:
        found: list[Device] = []
        links = {
            link.resolve(): str(link) for link in sorted(Path("/dev/v4l/by-id").glob("*-index0"))
        }
        nodes = Path("/sys/class/video4linux").glob("video*")
        for node in sorted(nodes, key=lambda item: int(item.name.removeprefix("video") or 0)):
            with contextlib.suppress(OSError):
                name = (node / "name").read_text(encoding="utf-8").strip()
                first = (node / "index").read_text(encoding="ascii").strip() == "0"
                path = Path("/dev") / node.name
                if first and path.exists() and not name.startswith(NOT_A_CAMERA):
                    # Webcams repeat their name: "HD Webcam C270: HD Webcam C270"
                    found.append(Device(links.get(path, str(path)), name.split(":")[0].strip()))
        if shutil.which("rpicam-hello"):
            listing = _output("rpicam-hello", "--list-cameras")
            sensor = re.search(r"^\d+ : (\S+)", listing, re.MULTILINE)
            if sensor:
                found.append(Device("pi", f"Pi camera ({sensor.group(1)})"))
        return found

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
        return [
            str(port) for kind in ("ttyACM*", "ttyUSB*") for port in sorted(Path("/dev").glob(kind))
        ]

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
        # The card name still fits after a reboot, the card number may not.
        names = [device["short_name"] for device in list_alsa_devices(kind)]
        return [Device(name, name) for name in dict.fromkeys(names)]

    def speak(self, config: RobotConfig, text: str) -> None:
        from .tts import create_tts_profile

        create_tts_profile(config).run_say(text)

    # Service

    def has_service(self) -> bool:
        return bool(shutil.which("systemctl")) and _succeeds(
            "systemctl", "cat", SERVICE, timeout=10
        )

    def service_running(self) -> bool:
        return _succeeds("systemctl", "is-active", "-q", SERVICE, timeout=10)

    def stop_service(self) -> None:
        _succeeds("systemctl", "stop", SERVICE, timeout=60)

    def start_service(self) -> bool:
        _succeeds("systemctl", "reset-failed", SERVICE, timeout=10)
        return _succeeds("systemctl", "enable", "-q", SERVICE, timeout=30) and _succeeds(
            "systemctl", "restart", SERVICE, timeout=60
        )

    def service_state(self) -> ServiceState:
        shown = _output("systemctl", "show", "-p", "InvocationID", "-p", "ActiveState", SERVICE)
        values = dict(line.split("=", 1) for line in shown.splitlines() if "=" in line)
        invocation = values.get("InvocationID", "")
        log = ""
        if invocation:
            log = _output(
                *("journalctl", f"_SYSTEMD_INVOCATION_ID={invocation}"),
                *("-o", "cat", "--no-pager", "-n", "2000"),
            )
        return read_service_state(log, values.get("ActiveState", ""))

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
            self._adapter.apply_emergency_stop()
