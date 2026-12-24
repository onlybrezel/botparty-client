"""Writes the configuration file. config.py reads it."""

from __future__ import annotations

import grp
import os
import tempfile
from dataclasses import fields
from pathlib import Path
from typing import Any

import yaml

from .config import (
    CameraConfig,
    HardwareConfig,
    RobotConfig,
    SafetyConfig,
    ServerConfig,
    TTSConfig,
    default_state_directory,
    parse_config,
)

SERVICE_GROUP = "botparty"
HEADER = """\
# Change this file with: sudo botparty-robot setup
# All settings: https://github.com/onlybrezel/botparty-client/blob/main/docs/configuration.md
"""


class _Dumper(yaml.SafeDumper):
    """Blocks on separate lines, but pins and other short lists in one: [17, 18]."""


_Dumper.add_representer(
    list,
    lambda dumper, items: dumper.represent_sequence(
        "tag:yaml.org,2002:seq", items, flow_style=not any(isinstance(i, dict) for i in items)
    ),
)


def _changed(value: Any, default: Any) -> dict[str, Any]:
    return {
        item.name: getattr(value, item.name)
        for item in fields(value)
        if getattr(value, item.name) != getattr(default, item.name)
    }


def _hardware(hardware: HardwareConfig) -> dict[str, Any]:
    if hardware.type == "none":
        return {}
    usual = parse_config({"hardware": {"type": hardware.type}}).hardware.options
    options = {key: item for key, item in hardware.options.items() if usual.get(key) != item}
    return {"type": hardware.type, **options}


def _listed_camera(camera: CameraConfig) -> dict[str, Any]:
    usual = CameraConfig(id=camera.id, label=camera.id.replace("_", " ").replace("-", " ").title())
    return {"id": camera.id, "device": camera.device, **_changed(camera, usual)}


def config_to_dict(config: RobotConfig) -> dict[str, Any]:
    """Only what differs from the defaults, so that the file stays short."""

    result: dict[str, Any] = {"server": _changed(config.server, ServerConfig())}
    result["server"].pop("device_key", None)
    if has_camera_list(config):
        result["cameras"] = [_listed_camera(camera) for camera in config.cameras]
    else:
        result["camera"] = _changed(config.camera, CameraConfig())
    if config.microphone != "off":
        result["microphone"] = config.microphone
    result["hardware"] = _hardware(config.hardware)
    result["tts"] = _changed(config.tts, TTSConfig())
    result["safety"] = _changed(config.safety, SafetyConfig())
    if config.state_directory != default_state_directory():
        result["state_directory"] = str(config.state_directory)
    return {name: value for name, value in result.items() if value}


def has_camera_list(config: RobotConfig) -> bool:
    return len(config.cameras) > 1 or config.camera.id != CameraConfig().id


def share_with_service(path: Path) -> None:
    """Let the service read a file that root wrote, and nobody else."""

    if os.geteuid() != 0:
        return
    try:
        group = grp.getgrnam(SERVICE_GROUP).gr_gid
    except KeyError:
        return
    os.chown(path, 0, group)
    path.chmod(0o640)


def write_config(config: RobotConfig, path: Path) -> None:
    """Replace the file in one step."""

    content = HEADER + yaml.dump(
        config_to_dict(config), Dumper=_Dumper, sort_keys=False, allow_unicode=True
    )
    path.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        share_with_service(temporary)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
