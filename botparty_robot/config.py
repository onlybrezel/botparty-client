"""Reads config.yaml.

Wrong or unknown settings never stop the robot: each one adds a plain sentence to
``config.problems`` and the default is used. Only a file that cannot be read, or a
bad server address, raises ``ConfigError``. A missing claim token is an empty string.
"""

from __future__ import annotations

import copy
import difflib
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlsplit

import yaml

DEFAULT_PATH = Path("/etc/botparty/config.yaml")
DEFAULT_URL = "https://botparty.live"
EXAMPLES_URL = "https://github.com/onlybrezel/botparty-client/tree/main/examples/hardware"
NO_TOKEN = (
    "No claim token set. Copy it from Dashboard > your robot, then run: sudo botparty-robot setup"
)
HARDWARE_TYPES = ("none", "l298n", "serial", "motor_hat", "custom")
MOVED_TO_EXAMPLES = (
    *("adafruit_pwm", "gopigo3", "maestro_servo", "max7219", "mc33926", "mdd10"),
    *("megapi_board", "motozero", "mqtt_pub", "owi_arm", "pololu", "thunderborg"),
)

T = TypeVar("T")
Raw = dict[str, Any]


class ConfigError(Exception):
    """The configuration cannot be used. The text is meant for the user."""


@dataclass
class ServerConfig:
    claim_token: str = field(default="", repr=False)
    url: str = DEFAULT_URL
    allow_insecure: bool = False
    device_key: str = field(default="", repr=False)  # not a setting, filled in at the start


@dataclass
class CameraConfig:
    id: str = "front"
    label: str = "Front"
    device: str = "auto"  # auto, pi, off or a path
    width: int = 1280
    height: int = 720
    fps: int = 25
    bitrate: int = 1200  # kbit/s
    on_demand: bool = False
    fourcc: str | None = None
    encoder: str = "auto"


@dataclass
class HardwareConfig:
    type: str = "none"
    options: Raw = field(default_factory=dict)  # checked, with defaults filled in


@dataclass
class TTSConfig:
    enabled: bool = False
    voice: str = "en"
    volume: int = 80
    speaker: str = "default"
    allow_anonymous: bool = True
    blocked_senders: list[str] = field(default_factory=list)
    max_characters: int = 300


@dataclass
class SafetyConfig:
    max_run_time_ms: int = 1000


def default_state_directory() -> Path:
    if configured := os.environ.get("BOTPARTY_STATE_DIR", "").strip():
        return Path(configured).expanduser()
    base = os.environ.get("XDG_STATE_HOME", "").strip() or "~/.local/state"
    return Path(base).expanduser() / "botparty"


@dataclass
class RobotConfig:
    server: ServerConfig = field(default_factory=ServerConfig)
    camera: CameraConfig = field(default_factory=CameraConfig)  # always the first camera
    cameras: list[CameraConfig] = field(default_factory=list)  # every camera; empty when off
    microphone: str = "off"
    hardware: HardwareConfig = field(default_factory=HardwareConfig)
    tts: TTSConfig = field(default_factory=TTSConfig)
    safety: SafetyConfig = field(default_factory=SafetyConfig)
    state_directory: Path = field(default_factory=default_state_directory)
    path: Path | None = None
    problems: list[str] = field(default_factory=list)


# --- value checks: return the clean value or raise ValueError("must be ...") ---


def _boolean(value: Any) -> bool:
    if not isinstance(value, bool):
        raise ValueError("must be true or false")
    return value


def _text(value: Any) -> str:
    # YAML reads a bare "no" as false, and "no" is the code of the Norwegian voice.
    text = "no" if value is False else str(value).strip()
    if not text or isinstance(value, (dict, list)):
        raise ValueError("must be a text")
    return text


def _number(low: int, high: int) -> Callable[[Any], int]:
    def convert(value: Any) -> int:
        try:
            number = int(value, 0) if isinstance(value, str) else int(value)
        except (TypeError, ValueError):
            number = low - 1
        if isinstance(value, bool) or not low <= number <= high:
            raise ValueError(f"must be a number from {low} to {high}")
        return number

    return convert


def _number_list(low: int, high: int, count: int | None = None) -> Callable[[Any], list[int]]:
    def convert(value: Any) -> list[int]:
        items = value.split(",") if isinstance(value, str) else value
        items = [items] if isinstance(items, int) else items
        what = f"{count} different numbers" if count else "one or more different numbers"
        message = f"must be {what} from {low} to {high}, for example [{low + 1}, {low + 2}]"
        try:
            numbers = [_number(low, high)(item) for item in items]
        except (TypeError, ValueError):
            raise ValueError(message) from None
        if not numbers or len(set(numbers)) != len(numbers) or (count and len(numbers) != count):
            raise ValueError(message)
        return numbers

    return convert


def _choice(*choices: str) -> Callable[[Any], str]:
    def convert(value: Any) -> str:
        text = str(value).strip().lower()
        if text not in choices:
            raise ValueError(f"must be one of: {', '.join(choices)}")
        return text

    return convert


def _names(value: Any) -> list[str]:
    values = value if isinstance(value, list) else [value]
    return [_text(item) for item in values]


def _camera_device(value: Any) -> str:
    if isinstance(value, bool):  # YAML reads a bare "off" as false
        return "auto" if value else "off"
    if isinstance(value, int) and value >= 0:
        return f"/dev/video{value}"
    text = str(value).strip()
    if text.lower() in {"auto", "pi", "off", "none", "test"}:
        return text.lower().replace("none", "off")
    if not text.startswith("/dev/"):
        raise ValueError("must be auto, pi, off or a path like /dev/video0")
    return text


def _microphone(value: Any) -> str:
    if isinstance(value, bool):
        return "default" if value else "off"
    text = _text(value)
    return text.lower().replace("none", "off") if text.lower() in {"off", "none"} else text


def _camera_id(value: Any) -> str:
    text = str(value).strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", text):
        raise ValueError("must be a short name such as front or rear")
    return text


def _fourcc(value: Any) -> str:
    text = str(value).strip().upper()
    if len(text) != 4:
        raise ValueError("must have four letters, for example MJPG")
    return text


def _voice(value: Any) -> str:
    text = _text(value)
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_+-]*", text):
        raise ValueError("must be a voice such as en, de or en+f3")
    return text


def _token(value: Any) -> str:
    """Placeholders from the examples count as no token."""
    text = str(value).strip()
    placeholder = re.search(r"paste|your|token|\.\.|<|xxx", text, re.IGNORECASE)
    return "" if placeholder or len(text) < 8 else text


class _Section:
    """One block of the file. Whatever nobody asked for is reported by finish()."""

    def __init__(self, raw: Raw, name: str, problems: list[str]) -> None:
        self.raw = raw
        self.prefix = f"{name}." if name else ""
        self.problems = problems
        self.known: list[str] = []

    def get(self, key: str, default: T, convert: Callable[[Any], T]) -> T:
        self.known.append(key)
        value = self.raw.pop(key, None)
        if value is None:
            return default
        try:
            return convert(value)
        except ValueError as exc:
            used = "nothing" if default is None or default == [] else default
            self.problems.append(f"{self.prefix}{key} {exc}. Using {used} for now.")
            return default

    def finish(self) -> None:
        for key in self.raw:
            message = f'Unknown setting "{self.prefix}{key}".'
            close = difflib.get_close_matches(str(key).lower(), self.known, 1)
            if close:
                message += f' Did you mean "{self.prefix}{close[0]}"?'
            self.problems.append(message)


# --- settings from version 0.2 ---

_RENAMED = {
    "server.api_url": "server.url",
    "server.allow_insecure_dev_transport": "server.allow_insecure",
    "video.options.target_bitrate_kbps": "camera.bitrate",
    "video.options.video_codec": "camera.encoder",
    "video.options.audio_device": "microphone",
    "tts.playback_device": "tts.speaker",
    "tts.options.voice": "tts.voice",
    "state.directory": "state_directory",
}
_RENAMED_CAMERA = {
    "video.options.target_bitrate_kbps": "bitrate",
    "video.options.video_codec": "encoder",
    "video.options.audio_device": "microphone",
}
_REMOVED = (
    *("server.livekit_url", "server.device_key", "server.robot_auth_token"),
    *("server.report_capabilities_in_claim", "audio_source_camera_id", "video", "state"),
    *("camera.backend", "camera.buffer_size", "camera.warmup_frames"),
    *("tts.type", "tts.chat_to_tts", "tts.filter_urls", "tts.delay_ms", "tts.rate_limit_count"),
    *("tts.rate_limit_window_sec", "tts.daily_character_budget", "tts.operation_timeout_sec"),
    *("tts.options", "safety.command_ttl_ms", "safety.stop_timeout_ms"),
    *("safety.command_queue_size", "safety.require_media_for_motion"),
    *("diagnostics", "telemetry", "ota"),
)
_REMOVED_CAMERA = ("video", "backend", "buffer_size", "warmup_frames")
_REMOVED_HARDWARE = {
    "l298n": ("drive_seconds", "turn_seconds"),
    "serial": (
        *("device_name", "line_ending", "stop_command", "protocol"),
        *("write_timeout_sec", "ack_timeout_sec"),
    ),
    "motor_hat": ("drive_time", "turn_time", "i2c_bus", "up_motor", "open_motor"),
}


def _pop(raw: Raw, dotted: str) -> Any:
    *parents, key = dotted.split(".")
    for parent in parents:
        raw = raw.get(parent) or {}
        if not isinstance(raw, dict):
            return None
    return raw.pop(key, None)


def _rename(raw: Raw, names: dict[str, str], prefix: str, problems: list[str]) -> None:
    for old, new in names.items():
        value = _pop(raw, old)
        if value is None:
            continue
        problems.append(f"{prefix}{old} is now called {prefix}{new}.")
        target = raw
        *parents, key = new.split(".")
        for parent in parents:
            target = target.setdefault(parent, {})
        target.setdefault(key, value)


def _remove(raw: Raw, names: tuple[str, ...], prefix: str, problems: list[str]) -> None:
    gone = [prefix + name for name in names if _pop(raw, name) is not None]
    if gone:
        problems.append(f"No longer used, you can delete: {', '.join(gone)}.")


def _update_old_names(raw: Raw, problems: list[str]) -> None:
    video = raw.get("video")
    video_type = str(video.get("type", "")) if isinstance(video, dict) else ""
    if video_type == "none":
        raw.setdefault("camera", {})["device"] = "off"
    elif video_type == "ffmpeg_libcamera":
        raw.setdefault("camera", {})["device"] = "pi"
    elif video_type == "ffmpeg_arecord":
        raw.setdefault("microphone", _pop(raw, "video.options.audio_device") or True)
    else:  # the other modes had no sound
        _pop(raw, "video.options.audio_device")

    tts = raw.get("tts", {})
    engine = str(tts.get("type", "espeak"))
    if engine == "none" or tts.get("chat_to_tts") is False:
        tts["enabled"] = False
    elif engine != "espeak" and tts.get("enabled"):
        problems.append(f"The {engine} voice is gone. The robot now speaks with espeak.")
        _pop(raw, "tts.options.voice")

    _rename(raw, _RENAMED, "", problems)
    _remove(raw, _REMOVED, "", problems)


def _old_camera_entry(entry: Raw, name: str, problems: list[str]) -> bool:
    """Translate one old entry of the camera list. False means it was switched off."""
    _rename(entry, _RENAMED_CAMERA, name, problems)
    entry.pop("microphone", None)
    if (mode := entry.pop("publish_mode", None)) is not None:
        entry.setdefault("on_demand", mode == "on_demand")
    entry.pop("role", None)  # the first camera is the main one
    _remove(entry, _REMOVED_CAMERA, name, problems)
    return entry.pop("enabled", True) is not False


# --- building the configuration ---


def _camera(section: _Section, base: CameraConfig) -> CameraConfig:
    get = section.get
    return replace(
        base,
        device=get("device", base.device, _camera_device),
        width=get("width", base.width, _number(160, 7680)),
        height=get("height", base.height, _number(120, 4320)),
        fps=get("fps", base.fps, _number(1, 120)),
        bitrate=get("bitrate", base.bitrate, _number(100, 50_000)),
        on_demand=get("on_demand", base.on_demand, _boolean),
        fourcc=get("fourcc", base.fourcc, _fourcc),
        encoder=get("encoder", base.encoder, _text),
    )


def _camera_list(entries: Any, base: CameraConfig, problems: list[str]) -> list[CameraConfig]:
    if not isinstance(entries, list):
        problems.append("cameras must be a list. Using the camera block for now.")
        return [base]
    entries = [entry for entry in entries if isinstance(entry, dict)]
    entries.sort(key=lambda entry: entry.get("role") != "primary")
    cameras: list[CameraConfig] = []
    for number, entry in enumerate(entries[:8], start=1):
        name = str(entry.get("id") or number)
        if not _old_camera_entry(entry, f"cameras.{name}.", problems):
            continue
        section = _Section(entry, f"cameras.{name}", problems)
        camera_id = section.get("id", f"camera{number}" if number > 1 else "front", _camera_id)
        label = section.get("label", re.sub(r"[_-]", " ", camera_id).title(), _text)[:80]
        camera = _camera(section, replace(base, id=camera_id, label=label))
        section.finish()
        if camera.device == "off":
            continue
        for other in cameras:
            if other.id == camera.id or other.device == camera.device:
                same = "name" if other.id == camera.id else "device"
                problems.append(
                    f"Cameras {other.id} and {camera.id} have the same {same}. "
                    "The second one stays off."
                )
                break
        else:
            cameras.append(camera)
    if len(entries) > 8:
        problems.append("Only the first 8 cameras are used.")
    return cameras


def _hardware(raw: Raw, problems: list[str]) -> HardwareConfig:
    nested = raw.pop("options", None)
    if isinstance(nested, dict):
        raw = {**nested, **raw}
    off = "The motors stay off."
    kind = str(raw.pop("type", None) or "none").strip().lower().replace("-", "_")
    kind = {"serial_board": "serial", "false": "none"}.get(kind, kind)
    if kind in MOVED_TO_EXAMPLES:
        problems.append(
            f"hardware.type {kind} is now an example file. Save {EXAMPLES_URL}/{kind}.py as "
            f"robot.py next to config.yaml and set type: custom. {off}"
        )
        return HardwareConfig()
    if kind not in HARDWARE_TYPES:
        close = difflib.get_close_matches(kind, HARDWARE_TYPES, 1)
        hint = f'Did you mean "{close[0]}"?' if close else f"Use: {', '.join(HARDWARE_TYPES)}."
        problems.append(f'Unknown hardware.type "{kind}". {hint} {off}')
        return HardwareConfig()
    if kind == "none":
        return HardwareConfig()

    if kind == "serial" and raw.get("stop_command") not in (None, "stop"):
        problems.append('Your board now always receives "stop" as the stop command.')
    _remove(raw, _REMOVED_HARDWARE.get(kind, ()), "hardware.", problems)
    section = _Section(raw, "hardware", problems)
    get = section.get
    options: Raw
    if kind == "l298n":
        old = [f"{name}_pins" for name in ("forward", "backward", "left", "right")]
        if any(name in raw for name in old):
            problems.append(
                "hardware.forward_pins, backward_pins, left_pins and right_pins are replaced by "
                "left: [IN1, IN2] and right: [IN3, IN4], the two pins of each motor side."
            )
        for name in old:
            raw.pop(name, None)
        pins = _number_list(0, 27, 2)
        nothing: list[int] = []
        options = {"left": get("left", nothing, pins), "right": get("right", nothing, pins)}
        section.finish()
        if len({*options["left"], *options["right"]}) != 4:
            problems.append(f"The L298N needs four different pins in left and right. {off}")
            return HardwareConfig()
    elif kind == "serial":
        if raw.get("payload_mode") == "plain":
            raw["payload_mode"] = "line"
        options = {
            "device": get("device", "auto", _text),
            "baud_rate": get("baud_rate", 115200, _number(300, 4_000_000)),
            "payload_mode": get("payload_mode", "line", _choice("line", "json")),
        }
        section.finish()
    elif kind == "motor_hat":
        if (old_speed := raw.pop("drive_speed", None)) is not None:
            problems.append("hardware.drive_speed is now speed, in percent.")
            raw.setdefault("speed", old_speed)
        for key in ("speed", "turn_speed"):  # version 0.2 counted to 255
            value = raw.get(key)
            if isinstance(value, int) and (old_speed is not None or value > 100):
                raw[key] = max(1, min(100, round(value / 2.55)))
        speed = get("speed", 70, _number(1, 100))
        motors = _number_list(1, 4)
        options = {
            "address": get("address", 0x60, _number(0x03, 0x77)),
            "left_motors": get("left_motors", [1, 2], motors),
            "right_motors": get("right_motors", [3, 4], motors),
            "speed": speed,
            "turn_speed": get("turn_speed", speed, _number(1, 100)),
        }
        section.finish()
        if set(options["left_motors"]) & set(options["right_motors"]):
            problems.append(f"A motor cannot be both left and right. {off}")
            return HardwareConfig()
    else:  # every other key belongs to robot.py
        options = {"file": get("file", "robot.py", _text), **raw}
    return HardwareConfig(kind, options)


def _server_url(value: str, allow_insecure: bool) -> str:
    url = value.rstrip("/")
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        raise ConfigError("server.url is not a valid address.") from None
    if parts.scheme == "http" and host and not allow_insecure:
        raise ConfigError(
            "server.url must start with https://. For a test server at home, "
            "set allow_insecure: true under server."
        )
    if parts.scheme not in {"http", "https"} or not host or parts.username:
        raise ConfigError("server.url must look like https://botparty.live.")
    return url


def parse_config(raw: Raw, path: Path | None = None) -> RobotConfig:
    """Build the configuration from the loaded YAML."""
    raw = copy.deepcopy(raw)
    problems: list[str] = []
    # "camera: off" means the same as "camera: {device: off}".
    short = {"server": "claim_token", "camera": "device", "hardware": "type", "tts": "enabled"}
    for name, key in {**short, "safety": "max_run_time_ms"}.items():
        value = raw.get(name)
        if not isinstance(value, dict):
            raw[name] = {} if value is None else {key: value}
    _update_old_names(raw, problems)

    top = _Section(raw, "", problems)
    top.known += ["server", "camera", "cameras", "hardware", "tts", "safety"]

    server = _Section(raw.pop("server"), "server", problems)
    allow_insecure = server.get("allow_insecure", False, _boolean)
    server_config = ServerConfig(
        claim_token=server.get("claim_token", "", _token),
        url=_server_url(server.get("url", DEFAULT_URL, _text), allow_insecure),
        allow_insecure=allow_insecure,
    )
    server.finish()
    if override := os.environ.get("BOTPARTY_CLAIM_TOKEN", "").strip():
        server_config.claim_token = _token(override)

    camera_section = _Section(raw.pop("camera"), "camera", problems)
    camera = _camera(camera_section, CameraConfig())
    camera_section.finish()
    entries = raw.pop("cameras", None)
    cameras = _camera_list(entries, camera, problems) if entries else [camera]
    cameras = [item for item in cameras if item.device != "off"]

    hardware = _hardware(raw.pop("hardware"), problems)

    tts = _Section(raw.pop("tts"), "tts", problems)
    tts_config = TTSConfig(
        enabled=tts.get("enabled", False, _boolean),
        voice=tts.get("voice", "en", _voice),
        volume=tts.get("volume", 80, _number(0, 100)),
        speaker=tts.get("speaker", "default", _text),
        allow_anonymous=tts.get("allow_anonymous", True, _boolean),
        blocked_senders=tts.get("blocked_senders", [], _names),
        max_characters=tts.get("max_characters", 300, _number(1, 2000)),
    )
    tts.finish()

    safety = _Section(raw.pop("safety"), "safety", problems)
    safety_config = SafetyConfig(safety.get("max_run_time_ms", 1000, _number(100, 10_000)))
    safety.finish()

    microphone = top.get("microphone", "off", _microphone)
    state = top.get("state_directory", "", _text)
    top.finish()
    return RobotConfig(
        server=server_config,
        camera=cameras[0] if cameras else replace(camera, device="off"),
        cameras=cameras,
        microphone=microphone,
        hardware=hardware,
        tts=tts_config,
        safety=safety_config,
        state_directory=Path(state).expanduser() if state else default_state_directory(),
        path=path,
        problems=problems,
    )


def config_path(path: str | Path | None = None) -> Path:
    """--config, then BOTPARTY_CONFIG, then the installed file."""
    return Path(path or os.environ.get("BOTPARTY_CONFIG") or DEFAULT_PATH).expanduser().absolute()


def _yaml_problem(name: str, text: str, error: yaml.YAMLError) -> str:
    mark = getattr(error, "problem_mark", None)
    if mark is None:
        return f"{name} is not a valid text file."
    lines = text.splitlines()
    for number in (mark.line, mark.line - 1):
        line = lines[number] if 0 <= number < len(lines) else ""
        if "\t" in line[: len(line) - len(line.lstrip())]:
            return f"{name} line {number + 1}: use spaces, not tabs."
    detail = getattr(error, "problem", None) or "cannot be read"
    return (
        f"{name} line {min(mark.line + 1, max(1, len(lines)))}: {detail}. "
        "Check the spaces, colons and quotes in this line and the one above."
    )


def load_config(path: str | Path | None = None) -> RobotConfig:
    """Read the file. Raises ConfigError with a sentence for the user."""
    file = config_path(path)
    try:
        text = file.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(f"No configuration at {file}. Run: sudo botparty-robot setup") from None
    except PermissionError:
        raise ConfigError(
            f"Cannot read {file}. Fix: sudo chown root:botparty {file} && sudo chmod 640 {file}"
        ) from None
    except (OSError, UnicodeError):
        raise ConfigError(f"Cannot read {file}. It must be a text file.") from None
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(_yaml_problem(file.name, text, exc)) from None
    if raw is not None and not isinstance(raw, dict):
        raise ConfigError(f'{file.name} must contain settings such as "server:".')
    return parse_config(raw or {}, file)


def check_config(path: str | Path | None = None) -> list[str]:
    """Everything that is wrong with the file, in plain sentences. Empty means fine."""
    try:
        config = load_config(path)
    except ConfigError as exc:
        return [str(exc)]
    missing_token = [] if config.server.claim_token else [NO_TOKEN]
    return missing_token + config.problems
