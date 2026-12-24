from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

import botparty_robot.audio as audio_module
from botparty_robot.audio import FRAME_BYTES, MicrophoneError, microphone_frames

CARD = {"hw": "1,0", "name": "Webcam", "short_name": "C270", "device_name": "USB Audio"}
CARD |= {"card": "1", "device": "0", "device_short_name": "USB"}


def record(device: str) -> tuple[int, str]:
    async def run() -> tuple[int, str]:
        count = 0
        try:
            async for data in microphone_frames(device):
                assert len(data) == FRAME_BYTES
                count += 1
        except MicrophoneError as exc:
            return count, str(exc)
        return count, ""

    return asyncio.run(run())


def test_default_uses_the_first_microphone_and_names_the_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    program = tmp_path / "arecord"
    program.write_text(
        f'#!/bin/sh\necho "$@" > {tmp_path}/arguments\nhead -c {FRAME_BYTES * 3} /dev/zero\n'
        'echo "arecord: main:852: audio open error: Device or resource busy" >&2\nexit 1\n',
        encoding="utf-8",
    )
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setattr(audio_module, "list_alsa_devices", lambda _kind: [CARD])
    assert record("default") == (3, "The microphone is in use by another program.")
    assert "-D plughw:1,0 " in (tmp_path / "arguments").read_text(encoding="utf-8")

    monkeypatch.setattr(audio_module, "list_alsa_devices", lambda _kind: [])
    assert record("default") == (0, "No microphone found. Check the cable.")
