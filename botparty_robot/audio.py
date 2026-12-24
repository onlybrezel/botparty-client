"""Microphone and sound card helpers."""

from __future__ import annotations

import asyncio
import contextlib
import re
import shutil
import subprocess
from collections.abc import AsyncGenerator
from typing import Literal

from .process_group import run_sandboxed, spawn_pipeline, stop_process

DeviceKind = Literal["playback", "capture"]


SAMPLE_RATE = 48_000
FRAME_SAMPLES = SAMPLE_RATE // 50  # 20 ms
FRAME_BYTES = FRAME_SAMPLES * 2  # 16 bit, one channel


class MicrophoneError(Exception):
    """The microphone gives no sound. The text is meant for the user."""


async def microphone_frames(device: str) -> AsyncGenerator[bytes]:
    """Yield 20 ms pieces of sound until the microphone stops."""
    if device == "test":
        command = ["ffmpeg", "-nostdin", "-loglevel", "error", "-re", "-f", "lavfi"]
        command += ["-i", f"sine=frequency=440:sample_rate={SAMPLE_RATE}", "-f", "s16le", "pipe:1"]
    elif shutil.which("arecord") is None:
        raise MicrophoneError("arecord is not installed. Run: sudo apt install alsa-utils")
    else:
        source = await asyncio.to_thread(_capture_device, device)
        command = ["arecord", "-q", "-D", source, "-t", "raw"]
        command += ["-f", "S16_LE", "-c", "1", "-r", str(SAMPLE_RATE)]
    process = await spawn_pipeline([command])
    assert process.stdout is not None and process.stderr is not None
    errors = asyncio.create_task(process.stderr.read(4096))
    try:
        while True:
            yield await asyncio.wait_for(process.stdout.readexactly(FRAME_BYTES), 10)
    except (asyncio.IncompleteReadError, TimeoutError):
        pass
    finally:
        await stop_process(process)
        text = ""
        with contextlib.suppress(TimeoutError):
            text = (await asyncio.wait_for(errors, 1)).decode("utf-8", errors="replace")
    raise MicrophoneError(_explain(text))


def _capture_device(device: str) -> str:
    """Boards often have no default microphone, so take the first one that exists."""
    microphones = list_alsa_devices("capture")
    if not microphones:
        raise MicrophoneError("No microphone found. Check the cable.")
    if device == "default":
        return f"plughw:{microphones[0]['hw']}"
    return resolve_alsa_device(device, "capture")


def _explain(text: str) -> str:
    if "resource busy" in text.lower():
        return "The microphone is in use by another program."
    if "permission denied" in text.lower():
        return "No permission for the microphone. Add the robot's user to the group audio."
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return f"The microphone stopped. {lines[-1][:200] if lines else ''}".strip()


def list_alsa_devices(kind: DeviceKind = "playback") -> list[dict[str, str]]:
    command = ["aplay", "-l"] if kind == "playback" else ["arecord", "-l"]
    if shutil.which(command[0]) is None:
        return []

    try:
        output = run_sandboxed(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=3,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []

    devices: list[dict[str, str]] = []
    pattern = re.compile(r"card (\d+): ([^\[]+)\[([^\]]+)\], device (\d+): ([^\[]+)\[([^\]]+)\]")
    for line in output.splitlines():
        match = pattern.search(line)
        if not match:
            continue
        card, short_name, name, device, dev_short, dev_name = match.groups()
        devices.append(
            {
                "hw": f"{card},{device}",
                "card": card,
                "device": device,
                "name": name.strip(),
                "short_name": short_name.strip(),
                "device_name": dev_name.strip(),
                "device_short_name": dev_short.strip(),
            }
        )
    return devices


def resolve_alsa_device(spec: str | None, kind: DeviceKind = "playback") -> str:
    if not spec:
        return "default"
    normalized = spec.strip()
    if normalized in {"default", "pulse"}:
        return normalized
    if normalized.startswith(("hw:", "plughw:")):
        match = re.match(r"^(?:plug)?hw:(\d+)(?:,(\d+))?$", normalized)
        if match:
            card = match.group(1)
            device = match.group(2) or "0"
            requested = f"{card},{device}"
            available = {entry["hw"] for entry in list_alsa_devices(kind)}
            if requested in available:
                return normalized
            return "default"
        return normalized
    if re.fullmatch(r"\d+(,\d+)?", normalized):
        card_device = f"{normalized},0" if "," not in normalized else normalized
        available = {entry["hw"] for entry in list_alsa_devices(kind)}
        if card_device in available:
            return f"plughw:{normalized}"
        return "default"

    lowered = normalized.lower()
    for device in list_alsa_devices(kind):
        haystacks = [
            device["name"].lower(),
            device["short_name"].lower(),
            device["device_name"].lower(),
            device["device_short_name"].lower(),
        ]
        if any(lowered in item for item in haystacks):
            return f"plughw:{device['hw']}"
    return normalized


def resolve_alsa_card(spec: str | None, kind: DeviceKind = "playback") -> str | None:
    resolved = resolve_alsa_device(spec, kind)
    match = re.match(r"(?:plug)?hw:(\d+)(?:,\d+)?", resolved)
    if match:
        return match.group(1)

    normalized = (spec or "").strip().lower()
    for device in list_alsa_devices(kind):
        haystacks = [
            device["name"].lower(),
            device["short_name"].lower(),
            device["device_name"].lower(),
            device["device_short_name"].lower(),
        ]
        if normalized and any(normalized in item for item in haystacks):
            return device["card"]
    return None


def set_alsa_volume(spec: str | None, level: int) -> bool:
    if shutil.which("amixer") is None:
        return False

    card = resolve_alsa_card(spec, "playback")
    if card is None:
        return False

    target = f"{max(0, min(level, 100))}%"
    for control in ("PCM", "Speaker", "Master"):
        try:
            result = run_sandboxed(
                ["amixer", "-c", str(card), "sset", control, target],
                check=False,
                capture_output=True,
                text=True,
                timeout=3,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode == 0:
            return True
    return False
