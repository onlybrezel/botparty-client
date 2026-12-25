"""Microphone and sound card helpers."""

from __future__ import annotations

import asyncio
import contextlib
import re
import shutil
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Literal

from .process_group import run_program, spawn_pipeline, stop_process

DeviceKind = Literal["playback", "capture"]


@dataclass(frozen=True, slots=True)
class AlsaDevice:
    address: str  # such as 1,0
    card_id: str  # stays the same after a reboot, the number may not
    name: str
    device_name: str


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
        return f"plughw:{microphones[0].address}"
    return resolve_alsa_device(device, "capture")


def _explain(text: str) -> str:
    if "resource busy" in text.lower():
        return "The microphone is in use by another program."
    if "permission denied" in text.lower():
        return "No permission for the microphone. Add the robot's user to the group audio."
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return f"The microphone stopped. {lines[-1][:200] if lines else ''}".strip()


def list_alsa_devices(kind: DeviceKind = "playback") -> list[AlsaDevice]:
    output = run_program("aplay" if kind == "playback" else "arecord", "-l", timeout=3).stdout
    pattern = r"^card (\d+): (.+?) \[(.+?)\], device (\d+): .*?\[(.*?)\]"
    return [
        AlsaDevice(f"{card},{device}", card_id, name.strip(), device_name.strip())
        for card, card_id, name, device, device_name in re.findall(pattern, output, re.M)
    ]


def sound_device_exists(spec: str, kind: DeviceKind) -> bool:
    if spec.lower() == "default" or ":" in spec or resolve_alsa_device(spec, kind) != spec:
        return True
    program = "aplay" if kind == "playback" else "arecord"
    return spec in run_program(program, "-L", timeout=3).stdout.splitlines()  # such as pulse


def resolve_alsa_device(spec: str, kind: DeviceKind = "playback") -> str:
    """Turn a name from the list, or a part of it, into an address for aplay and arecord."""
    wanted = spec.strip().lower()
    if wanted in {"", "default"}:
        return "default"
    if re.fullmatch(r"\d+(,\d+)?", wanted):
        return f"plughw:{wanted}"
    devices = list_alsa_devices(kind)
    for device in devices:
        if wanted == device.card_id.lower():
            return f"plughw:{device.address}"
    for device in devices:
        if wanted in f"{device.name}\n{device.device_name}".lower():
            return f"plughw:{device.address}"
    return spec
