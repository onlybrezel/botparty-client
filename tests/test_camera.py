from __future__ import annotations

import asyncio
import os
import struct
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import botparty_robot.camera as camera_module
from botparty_robot.camera import CameraError, CameraStream, explain, find_camera, inspect_h264

SPS, PPS = b"\0\0\0\1\x67sps", b"\0\0\0\1\x68pps"
KEY, DELTA = b"\0\0\0\1\x65key", b"\0\0\0\1\x41delta"
# What ffmpeg 7 prints for a Logitech C920.
C920_FORMATS = """\
[video4linux2,v4l2 @ 0x55d0] Raw       :     yuyv422 :           YUYV 4:2:2 : 640x480 1280x720
[video4linux2,v4l2 @ 0x55d0] Compressed:        h264 :                H.264 : 640x480 1280x720
[video4linux2,v4l2 @ 0x55d0] Compressed:       mjpeg :          Motion-JPEG : 640x480 1920x1080
[in#0 @ 0x55d0] Error opening input: Immediate exit requested
"""


def settings(**changes: Any) -> Any:
    values = {"id": "front", "label": "Front", "device": "test", "width": 1280, "height": 720}
    values |= {"fps": 25, "bitrate": 1200, "on_demand": False, "fourcc": None, "encoder": "auto"}
    return SimpleNamespace(**(values | changes))


def avi(*frames: bytes) -> bytes:
    chunks = (b"00dc" + struct.pack("<I", len(f)) + f + b"\0" * (len(f) % 2) for f in frames)
    return b"RIFF....AVI LIST....hdrl....LIST....movi" + b"".join(chunks)


@pytest.fixture
def fake_ffmpeg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Put a shell script named ffmpeg first in PATH."""

    def install(script: str) -> None:
        program = tmp_path / "ffmpeg"
        program.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
        program.chmod(0o755)

    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setattr(camera_module, "_working_encoders", {"h264_v4l2m2m": False})
    return install


def collect(stream: CameraStream) -> tuple[list[tuple[bytes, bool]], str]:
    async def run() -> tuple[list[tuple[bytes, bool]], str]:
        frames = []
        try:
            async for frame in stream.frames(1200):
                frames.append(frame)
        except CameraError as exc:
            return frames, str(exc)
        return frames, ""

    return asyncio.run(run())


def test_frames_start_with_a_keyframe_and_every_keyframe_has_the_headers(
    fake_ffmpeg: Any, tmp_path: Path
) -> None:
    data = avi(DELTA, SPS + PPS + KEY, b"", DELTA, KEY)
    (tmp_path / "video.avi").write_bytes(data)
    fake_ffmpeg(f"cat {tmp_path}/video.avi")
    frames, error = collect(CameraStream(settings()))
    assert frames == [(SPS + PPS + KEY, True), (DELTA, False), (SPS + PPS + KEY, True)]
    assert error == "Camera test stopped."


def test_inspect_h264_finds_the_picture_after_the_headers() -> None:
    assert inspect_h264(SPS + PPS + KEY) == ({7, 8, 5}, len(SPS + PPS))
    assert inspect_h264(DELTA) == ({1}, 0)


@pytest.mark.parametrize(
    ("output", "message"),
    [
        (
            "[video4linux2,v4l2 @ 0x5] ioctl(VIDIOC_STREAMON): Device or resource busy\n"
            "Error opening input files: Device or resource busy",
            "Camera /dev/video0 is in use by another program.",
        ),
        (
            "[video4linux2,v4l2 @ 0x5] Cannot open video device /dev/video0: Permission denied",
            "No permission for /dev/video0. Add the robot's user to the group video.",
        ),
        (
            "[video4linux2,v4l2 @ 0x5] ioctl(VIDIOC_DQBUF): No such device",
            "Camera /dev/video0 was unplugged.",
        ),
        (
            "[vost#0:0/h264_foo @ 0x1] Unknown encoder 'h264_foo'\n"
            "[vf#0:0 @ 0x2] Error sending frames to consumers: Invalid argument\n"
            "[out#0/avi @ 0x3] Nothing was written into output file\n",
            "Camera /dev/video0 stopped. Unknown encoder 'h264_foo'",
        ),
    ],
)
def test_explain_uses_plain_words_or_the_last_useful_line(output: str, message: str) -> None:
    assert explain("/dev/video0", [output]) == message


def test_a_missing_ffmpeg_names_the_command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(camera_module.shutil, "which", lambda _name: None)
    _frames, error = collect(CameraStream(settings()))
    assert error == "ffmpeg is not installed. Run: sudo apt install ffmpeg"


def test_auto_takes_the_first_free_camera_and_then_the_pi_camera(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found = [("/dev/v4l/by-id/usb-C270-index0", "C270"), ("/dev/video4", "Other")]
    monkeypatch.setattr(camera_module, "list_cameras", lambda: found)
    monkeypatch.setattr(camera_module, "has_pi_camera", lambda: True)
    assert find_camera("auto") == found[0][0]
    assert find_camera("auto", [found[0][0]]) == "/dev/video4"
    found.clear()
    assert find_camera("auto") == "pi"
    with pytest.raises(CameraError, match="No camera found"):
        find_camera("auto", ["pi"])


def test_a_wrong_device_lists_the_cameras_that_exist(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(camera_module, "list_cameras", lambda: [("/dev/video2", "C270")])
    with pytest.raises(CameraError) as error:
        find_camera("/dev/missing-camera")
    assert str(error.value) == "No camera at /dev/missing-camera. Found: /dev/video2 (C270)."


def test_encoder_choice(fake_ffmpeg: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "formats").write_text(C920_FORMATS, encoding="utf-8")
    fake_ffmpeg(f"cat {tmp_path}/formats >&2; exit 1")
    device = str(tmp_path / "formats")

    def choose(**changes: Any) -> tuple[str, str]:
        return CameraStream(settings(device=device, **changes))._choose()

    assert choose() == ("h264", "copy")
    assert choose(width=1920, height=1080) == ("mjpeg", "libx264")
    assert choose(encoder="libx264") == ("mjpeg", "libx264")
    assert choose(fourcc="YUYV") == ("yuyv422", "libx264")
    monkeypatch.setitem(camera_module._working_encoders, "h264_v4l2m2m", True)
    assert choose(fourcc="MJPG") == ("mjpeg", "h264_v4l2m2m")


def test_camera_h264_without_regular_keyframes_is_encoded_instead(
    fake_ffmpeg: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "video.avi").write_bytes(avi(SPS + PPS + KEY, *[DELTA] * 50))
    fake_ffmpeg(f"cat {tmp_path}/video.avi; exec sleep 20")
    monkeypatch.setattr(camera_module, "MAX_KEYFRAME_GAP_SECONDS", -1.0)
    stream = CameraStream(settings(device=str(tmp_path / "video.avi"), fourcc="H264"))
    assert stream._choose() == ("h264", "copy")
    assert collect(stream) == ([], "")
    assert stream._choose()[1] == "libx264"


def test_a_silent_camera_is_reported_and_its_process_ends(
    fake_ffmpeg: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_ffmpeg(f"echo $$ > {tmp_path}/pid; trap '' TERM; sleep 30 & wait")
    monkeypatch.setattr(camera_module, "NO_PICTURE_SECONDS", 0.5)
    started = time.monotonic()
    _frames, error = collect(CameraStream(settings()))
    assert error == "Camera test sends no picture."
    assert time.monotonic() - started < 5
    group = int((tmp_path / "pid").read_text())
    with pytest.raises(ProcessLookupError):
        for _ in range(100):  # init needs a moment to collect the killed child
            os.killpg(group, 0)
            time.sleep(0.02)


def test_the_pi_camera_is_piped_into_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(camera_module.shutil, "which", lambda name: f"/usr/bin/{name}")
    stream = CameraStream(settings(device="pi"))
    stream.device = "pi"
    camera, ffmpeg = stream._commands("", "libx264", 800)
    assert camera[0] == "/usr/bin/rpicam-vid"
    assert ffmpeg[ffmpeg.index("-i") + 1] == "pipe:0"
    assert ffmpeg[ffmpeg.index("-b:v") + 1] == "800k"
    assert ffmpeg[ffmpeg.index("-g") + 1] == "25"  # one keyframe per second
