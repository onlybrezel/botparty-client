"""botparty-robot check: what works, what does not, and how to fix it."""

from __future__ import annotations

import ast
import importlib.util
import os
import shutil
import socket
import ssl
import stat
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

from .audio import DeviceKind
from .config import DEFAULT_URL, NO_TOKEN, CameraConfig, ConfigError, RobotConfig, load_config
from .devices import Computer, ServiceState

START_SECONDS = 15  # for a robot that was started a moment ago
SETUP = "sudo botparty-robot setup"
LIBRARIES = {"l298n": "RPi", "serial": "serial", "motor_hat": "smbus2"}


@dataclass(frozen=True, slots=True)
class Result:
    ok: bool
    text: str
    fix: str = ""

    def __str__(self) -> str:
        line = f"{'OK' if self.ok else 'PROBLEM':<9}{self.text}"
        return f"{line}\n{'':9}{self.fix}" if self.fix else line


def ok(text: str) -> Result:
    return Result(True, text)


def problem(text: str, fix: str = "") -> Result:
    return Result(False, text, fix)


def check_network(url: str) -> Result:
    parts = urlsplit(url)
    host = parts.hostname or ""
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        with socket.create_connection((host, port), timeout=5) as connection:
            if parts.scheme == "https":
                context = ssl.create_default_context()
                with context.wrap_socket(connection, server_hostname=host):
                    pass
    except socket.gaierror:
        return problem(
            f"Network: {host} was not found.", "Check the Wi-Fi or network cable of the robot."
        )
    except ssl.SSLCertVerificationError as exc:
        if exc.verify_code in {9, 10}:  # not valid yet, or expired
            return problem(
                "Network: the clock of this computer is wrong.",
                "Fix: sudo timedatectl set-ntp true, then wait a minute.",
            )
        return problem(
            f"Network: no secure connection to {host}.",
            "Another device in your network may be blocking it. Try a different network.",
        )
    except OSError as exc:
        reason = exc.strerror or "no answer"
        return problem(
            f"Network: {host} does not answer ({reason}).",
            "Check the internet connection and try again in a few minutes.",
        )
    return ok(f"Network: {host} answers.")


def _check_permissions(path: Path) -> Iterator[Result]:
    """Root can read everything, so look at what the service would be allowed to do."""

    details = path.stat()
    mode = stat.S_IMODE(details.st_mode)
    try:
        group = path.group()
    except KeyError:
        group = ""
    fix = f"Fix: sudo chown root:botparty {path} && sudo chmod 640 {path}"
    readable = mode & 0o004 or (group == "botparty" and mode & 0o040)
    if not readable and path.owner() != "botparty":
        yield problem(f"The robot cannot read {path.name}.", fix)
    elif mode & 0o007:
        yield problem(
            f"Everyone on this computer can read the connection code in {path.name}.", fix
        )


def _check_camera(camera: CameraConfig, computer: Computer) -> Result:
    found = computer.cameras()
    listing = ", ".join(f"{device.value} ({device.label})" for device in found)
    if camera.device == "auto":
        if not found:
            return problem("Camera: none found.", "Plug it in, or turn video off with setup.")
        device, label = found[0].value, found[0].label
    elif camera.device == "pi":
        pi = [device for device in found if device.value == "pi"]
        if not pi:
            return problem(
                "Camera: no Pi camera found.",
                "Switch the Pi off, push the ribbon cable in firmly on both ends and start again.",
            )
        return ok(f"Camera: {pi[0].label}")
    else:
        device = camera.device
        if not Path(device).exists():
            hint = f"Found: {listing}. Run {SETUP} to select it." if found else "Plug it in."
            return problem(f"Camera: nothing at {device}.", hint)
        target = Path(device).resolve()
        label = next((d.label for d in found if Path(d.value).resolve() == target), device)
    users = "" if device == "pi" else computer.device_users(device)
    if users:
        return problem(
            f"The camera is in use by another program ({users}).", "Stop it and try again."
        )
    return ok(f"Camera: {label}")


def _check_motors(config: RobotConfig, computer: Computer) -> Result:
    kind = config.hardware.type
    options = config.hardware.options
    if kind == "none":
        return ok("Motors: none")
    if kind in LIBRARIES and importlib.util.find_spec(LIBRARIES[kind]) is None:
        return problem(
            f"Motors: a library for {kind} is missing.",
            "Run the install command again. It repairs the installation.",
        )
    if kind == "l298n" and not list(Path("/dev").glob("gpiochip*")):
        return problem("Motors: this computer has no GPIO pins.", "The L298N needs a Raspberry Pi.")
    if kind == "serial":
        ports = computer.serial_ports()
        device = options["device"]
        if device == "auto" and not ports:
            return problem("Motors: no USB board found.", "Plug the Arduino in with a data cable.")
        if device != "auto" and not Path(device).exists():
            hint = f"Found: {', '.join(ports)}. Run {SETUP} to select it."
            return problem(f"Motors: nothing on {device}.", hint if ports else "Plug it in.")
        return ok(f"Motors: board on {ports[0] if device == 'auto' else device}")
    if kind == "motor_hat":
        if not computer.i2c_enabled():
            return problem(
                "Motors: I2C is switched off.",
                "Run: sudo raspi-config > Interface Options > I2C, then reboot.",
            )
        if not computer.i2c_answers(options["address"]):
            return problem(
                f"Motors: the Motor HAT does not answer at {options['address']:#x}.",
                "Switch the Pi off and push the HAT firmly onto all pins.",
            )
    if kind == "custom":
        return _check_robot_file((config.path or Path()).parent / options["file"])
    return ok(f"Motors: {kind}")


def _check_robot_file(path: Path) -> Result:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except OSError:
        return problem(f"Motors: cannot read {path}.", f"Run {SETUP} to create one.")
    except SyntaxError as exc:
        return problem(f"Motors: {path.name} line {exc.lineno}: {exc.msg}.")
    functions = {item.name for item in tree.body if isinstance(item, ast.FunctionDef)}
    if "stop" not in functions:
        return problem(
            f"Motors: {path.name} has no stop function.",
            "Add def stop(robot): that switches all motors off.",
        )
    return ok(f"Motors: {path}")


def _check_sound(config: RobotConfig, computer: Computer) -> Iterator[Result]:
    if not config.tts.enabled:
        yield ok("Speaker: off")
    elif not (shutil.which("espeak-ng") or shutil.which("espeak")):
        yield problem("Speaker: the speech program is missing.", "Fix: sudo apt install espeak-ng")
    else:
        yield _check_sound_device("Speaker", config.tts.speaker, "playback", computer)
    if config.microphone == "off":
        yield ok("Microphone: off")
    else:
        yield _check_sound_device("Microphone", config.microphone, "capture", computer)


def _check_sound_device(what: str, name: str, kind: DeviceKind, computer: Computer) -> Result:
    if name == "test":
        return ok(f"{what}: test sound")
    found = computer.sound_devices(kind)
    if not found:
        return problem(f"{what}: none found.", f"Plug it in, or turn it off with {SETUP}.")
    if not computer.has_sound_device(name, kind):
        names = ", ".join(device.label for device in found)
        return problem(
            f'{what}: "{name}" was not found.',
            f"Plug it in, or run {SETUP} to choose another one. Found: {names}.",
        )
    return ok(f"{what}: {next((d.label for d in found if d.value == name), name)}")


def _check_service(service: ServiceState) -> Result:
    if service.state == "online":
        return ok("Robot: online")
    if service.state == "rejected":
        return problem(
            "BotParty rejected the connection code.",
            f"Create a new one under Advanced on the robot's page and run {SETUP}.",
        )
    if service.state == "stopped":
        why = f" The last message was: {service.detail}" if service.detail else ""
        return problem(
            f"The robot is not running.{why}", "Start: sudo systemctl start botparty-robot"
        )
    return problem(
        "The robot is running but not online yet.", service.detail or "Try again in a minute."
    )


def _guarded(name: str, step: Callable[[], Result]) -> Result:
    """One broken check must not hide the others."""

    try:
        return step()
    except Exception as exc:
        return problem(f"{name}: cannot be checked ({exc}).")


def run_check(path: Path, computer: Computer) -> list[Result]:
    results: list[Result] = []
    config: RobotConfig | None = None
    try:
        config = load_config(path)
    except ConfigError as exc:
        results.append(problem(str(exc)))
    else:
        found = [problem(text) for text in config.problems]
        if not config.server.claim_token:
            found.insert(0, problem(NO_TOKEN))
        if os.geteuid() == 0 and computer.has_service():
            found.extend(_check_permissions(path))
        results.extend(found or [ok(f"Settings: {path}")])

    url = config.server.url if config else DEFAULT_URL
    results.append(_guarded("Network", partial(check_network, url)))
    if config is None:
        return results
    for camera in config.cameras:
        results.append(_guarded("Camera", partial(_check_camera, camera, computer)))
    if not config.cameras:
        results.append(ok("Camera: off"))
    service = computer.service_state() if computer.has_service() else None
    if service and service.state == "starting":
        service = computer.wait_until_online(START_SECONDS)
    motors = _guarded("Motors", partial(_check_motors, config, computer))
    if motors.ok and service and service.motors:
        motors = problem(f"Motors: {service.motors}")
    results.append(motors)
    results.extend(_check_sound(config, computer))
    if service:
        results.append(_check_service(service))
    return results
