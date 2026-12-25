from __future__ import annotations

import asyncio
import contextlib
import itertools
import os
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

import botparty_robot.camera as camera_module
from botparty_robot.camera import (
    CameraError,
    CameraStream,
    PtsSplitter,
    closest_size,
    explain,
    find_camera,
    inspect_h264,
    split_avi,
)
from botparty_robot.config import CameraConfig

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
    values |= {"fps": 25, "bitrate": 1200, "fourcc": None, "encoder": "auto"}
    return CameraConfig(**(values | changes))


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


def test_equal_cameras_are_told_apart_by_their_socket(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class Devices(type(Path())):  # type: ignore[misc]
        def __new__(cls, *parts: Any) -> Any:
            return Path(str(Path(*parts)).replace("/dev", str(tmp_path), 1))

    monkeypatch.setattr(camera_module, "_camera_name", lambda _device: "HD Webcam")
    monkeypatch.setattr(camera_module, "Path", Devices)
    for folder, names in {
        "by-id": {"usb-Webcam-index0": 0},
        "by-path": {"usb-0:1.1-index0": 0, "usb-0:1.2-index0": 2},
    }.items():
        (tmp_path / "v4l" / folder).mkdir(parents=True)
        for name, number in names.items():
            (tmp_path / f"video{number}").touch()
            (tmp_path / "v4l" / folder / name).symlink_to(tmp_path / f"video{number}")
    monkeypatch.setattr(camera_module, "NUMBERED", f"{tmp_path}/video")
    found = [Path(device).name for device, _name in camera_module.list_cameras()]
    assert found == ["usb-0:1.1-index0", "usb-0:1.2-index0"]
    (tmp_path / "video2").unlink()
    (tmp_path / "v4l/by-path/usb-0:1.2-index0").unlink()
    found = [Path(device).name for device, _name in camera_module.list_cameras()]
    assert found == ["usb-Webcam-index0"]


def test_a_camera_mounted_upside_down_is_turned(
    fake_ffmpeg: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "formats").write_text(C920_FORMATS, encoding="utf-8")
    fake_ffmpeg(f"cat {tmp_path}/formats >&2; exit 1")
    for encoder in ("auto", "copy"):
        device = str(tmp_path / "formats")
        stream = CameraStream(settings(device=device, rotate=180, encoder=encoder))
        input_format, chosen = stream._choose()
        assert (input_format, chosen) == ("mjpeg", "libx264")
        [command] = stream._commands(input_format, chosen, 1200)
        assert ",hflip,vflip," in command[command.index("-vf") + 1]
    monkeypatch.setattr(camera_module.shutil, "which", lambda name: f"/usr/bin/{name}")
    [pi, ffmpeg] = _pi_commands(settings(device="pi", rotate=180))
    assert pi[pi.index("--rotation") + 1] == "180"
    assert "hflip" not in " ".join(ffmpeg)


def _pi_commands(camera: Any) -> list[list[str]]:
    stream = CameraStream(camera)
    stream.device = "pi"
    return stream._commands("", "libx264", 1200)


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
    monkeypatch.setattr(camera_module, "_is_pi_4", lambda: True)
    assert choose(fourcc="MJPG") == ("mjpeg", "libx264")
    assert choose(fourcc="MJPG", width=1920, height=1080) == ("mjpeg", "h264_v4l2m2m")


def test_the_closest_size_is_wide_and_within_the_limit() -> None:
    hp = "1920x1080 1280x720 1024x768 640x480 800x600 640x360"
    logitech = "640x480 800x448 864x480 960x720 1280x720 1600x896 1280x1024 1600x1200"
    assert closest_size(hp, 864, 480) == (640, 360)
    assert closest_size(logitech, 864, 480) == (864, 480)
    assert closest_size(logitech, 1920, 1080) == (1600, 896)
    assert closest_size("320x240 640x480", 1280, 720) == (640, 480)
    assert closest_size("1920x1080", 640, 360) is None
    assert closest_size("1920x1080 640x480 320x180", 864, 480) == (640, 480)


def test_a_pi_camera_gets_a_width_that_needs_no_padding(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(camera_module.shutil, "which", lambda name: f"/usr/bin/{name}")
    stream = CameraStream(settings(device="pi", width=864, height=480), closest=True)
    stream._choose()
    assert stream.size == "768x432"


def test_only_an_error_of_the_encoder_switches_it_off(
    fake_ffmpeg: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def attempt(message: str) -> bool:
        fake_ffmpeg(f"echo '{message}' >&2; exit 1")
        monkeypatch.setitem(camera_module._working_encoders, "h264_v4l2m2m", True)
        monkeypatch.setattr(camera_module, "_is_pi_4", lambda: False)
        collect(CameraStream(settings()))
        return camera_module._working_encoders["h264_v4l2m2m"]

    assert attempt("[in#0] [error] Device or resource busy")
    assert not attempt("[h264_v4l2m2m @ 0x1] [error] Could not find a valid device")


def test_a_stop_during_the_start_is_not_lost(
    fake_ffmpeg: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "video.avi").write_bytes(avi(SPS + PPS + KEY, DELTA))
    fake_ffmpeg(f"cat {tmp_path}/video.avi; exec sleep 20")
    stream = CameraStream(settings())
    spawn = camera_module.spawn_pipeline

    async def slow(*arguments: Any) -> Any:
        process = await spawn(*arguments)
        stream.stop()
        return process

    monkeypatch.setattr(camera_module, "spawn_pipeline", slow)
    assert collect(stream) == ([], "")


def test_a_changed_clock_starts_the_camera_again(fake_ffmpeg: Any, tmp_path: Path) -> None:
    (tmp_path / "video.avi").write_bytes(avi(SPS + PPS + KEY, DELTA))
    fake_ffmpeg(f"cat {tmp_path}/video.avi; exec sleep 20")
    stream = CameraStream(settings())
    stream._clock = time.time() - time.monotonic() - 2
    assert collect(stream) == ([], "")


def test_a_picture_from_the_website_takes_a_size_the_camera_offers(
    fake_ffmpeg: Any, tmp_path: Path
) -> None:
    (tmp_path / "formats").write_text(C920_FORMATS, encoding="utf-8")
    fake_ffmpeg(f"cat {tmp_path}/formats >&2; exit 1")
    device = str(tmp_path / "formats")

    def choose(**changes: Any) -> tuple[tuple[str, str], str]:
        stream = CameraStream(settings(device=device, **changes), closest=True)
        return stream._choose(), stream.size

    assert choose(width=1920, height=1080) == (("h264", "copy"), "1280x720")
    assert choose(width=1920, height=1080, fourcc="MJPG") == (("mjpeg", "libx264"), "1920x1080")
    assert choose(width=320, height=180, fourcc="MJPG") == (("mjpeg", "libx264"), "320x180")


def test_damaged_pictures_are_counted_and_do_not_hide_the_error(fake_ffmpeg: Any) -> None:
    warning = "[video4linux2 @ 0x1] [warning] Dequeued v4l2 buffer contains corrupted data (9 b)."
    fake_ffmpeg(f"echo '{warning}' >&2; echo '[in#0] [error] It broke' >&2; echo '{warning}' >&2")
    stream = CameraStream(settings())
    assert collect(stream) == ([], "Camera test stopped. It broke")
    assert stream.damaged == 2


def test_the_encoder_knows_the_frame_rate() -> None:
    stream = CameraStream(settings())
    stream.device = "/dev/video0"
    [command] = stream._commands("mjpeg", "libx264", 1200)
    # Without the time base libx264 spends almost no bits and the picture turns to mush.
    assert f"settb=1/{stream.settings.fps},setpts=N," in command[command.index("-vf") + 1]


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


def test_a_camera_that_was_only_paused_is_not_asked_again(
    fake_ffmpeg: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "video.avi").write_bytes(avi(SPS + PPS + KEY, DELTA))
    fake_ffmpeg(f"cat {tmp_path}/video.avi; exec sleep 20")
    stream = CameraStream(settings())
    asked: list[int] = []
    monkeypatch.setattr(stream, "_choose", lambda: asked.append(1) or ("", "libx264"))

    async def watch() -> None:
        async for _frame in stream.frames(1200):
            stream.stop()

    asyncio.run(watch())
    asyncio.run(watch())
    assert len(asked) == 1
    fake_ffmpeg("exit 1")  # now it was unplugged
    assert collect(stream)[1]
    collect(stream)
    assert len(asked) == 2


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


def test_an_old_pi_encodes_in_the_camera_program_and_a_pi_5_in_ffmpeg(
    fake_ffmpeg: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_ffmpeg("exit 1")
    monkeypatch.setattr(camera_module.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(camera_module, "_has_pi_encoder", lambda: True)
    stream = CameraStream(settings(device="pi"))
    assert stream._choose() == ("", "rpicam")
    [camera] = stream._commands("", "rpicam", 800)
    assert camera[0] == "/usr/bin/rpicam-vid" and "--inline" in camera
    assert camera[camera.index("--bitrate") + 1] == "800kbps"
    assert camera[camera.index("--intra") + 1] == "25"  # one keyframe per second

    monkeypatch.setattr(camera_module, "_has_pi_encoder", lambda: False)
    assert stream._choose() == ("", "libx264")
    camera, ffmpeg = stream._commands("", "libx264", 800)
    assert camera[camera.index("--codec") + 1] == "yuv420"
    assert ffmpeg[ffmpeg.index("-i") + 1] == "pipe:0"
    assert ffmpeg[ffmpeg.index("-b:v") + 1] == "800k"
    assert ffmpeg[ffmpeg.index("-g") + 1] == "25"


def test_rpicam_frames_end_at_the_time_line_without_waiting_for_the_next_frame() -> None:
    split = PtsSplitter(30)
    buffer = bytearray(SPS + PPS + KEY[:4])
    assert split(buffer) == []
    buffer += KEY[4:] + b"# timecode format v2\n0.000\n"
    assert split(buffer) == [SPS + PPS + KEY]
    # Pictures that end in digits, one after the other and together.
    pictures = [DELTA + tail for tail in (b"7", b"12", b"\n", b"3.5", b"", b"1", b"99")]
    for number, picture in enumerate(pictures[:4], 1):
        buffer += picture + b"%.3f\n" % (number * 100 / 3)
        assert split(buffer) == [picture]
    for number, picture in enumerate(pictures[4:], 300):
        buffer += picture + b"%.3f\n" % (number * 100 / 3)
    buffer += DELTA
    assert split(buffer) == pictures[4:]
    assert buffer == DELTA


def numbered(count: int) -> list[bytes]:
    """25 pictures per second with one keyframe per second."""
    return [
        SPS + PPS + KEY + b"%d" % number if number % 25 == 0 else DELTA + b"%d" % number
        for number in range(count)
    ]


def read_live(tmp_path: Path, fake_ffmpeg: Any, hold: Any) -> list[tuple[int, float, bool]]:
    """Play numbered pictures in real time. Returns (number, age in seconds, is keyframe)."""
    for number, picture in enumerate(numbered(100)):
        (tmp_path / f"{number}.avi").write_bytes(avi(picture)[0 if number == 0 else 40 :])
    player = (
        "import os,sys,time\nstart=time.monotonic()\n"
        f"open('{tmp_path}/start','w').write(str(start))\n"
        "for n in range(100):\n"
        " time.sleep(max(0,start+n/25-time.monotonic()))\n"
        f" os.write(1,open('{tmp_path}/%d.avi'%n,'rb').read())\n"
    )
    (tmp_path / "player.py").write_text(player, encoding="utf-8")
    fake_ffmpeg(f"exec {sys.executable} {tmp_path}/player.py")
    seen: list[tuple[int, float, bool]] = []

    async def run() -> None:
        with contextlib.suppress(CameraError):
            async for data, keyframe in CameraStream(settings()).frames(1200):
                number = int(data.rpartition(b"key" if keyframe else b"delta")[2])
                began = float((tmp_path / "start").read_text())
                seen.append((number, time.monotonic() - began - number / 25, keyframe))
                await hold(number)

    asyncio.run(run())
    return seen


def test_after_a_stall_only_new_pictures_are_shown(fake_ffmpeg: Any, tmp_path: Path) -> None:
    async def hold(number: int) -> None:
        if number == 10:
            time.sleep(1.2)  # nothing else in the program runs either

    seen = read_live(tmp_path, fake_ffmpeg, hold)
    numbers = [number for number, _age, _key in seen]
    assert numbers[:11] == list(range(11))
    number, _age, keyframe = seen[11]
    assert keyframe and number == 50  # held up until 40, so the last keyframe, 25, is too old
    assert numbers[11:] == list(range(50, 100))
    assert max(age for _number, age, _key in seen) < 0.3


def test_a_slow_reader_does_not_fall_behind(fake_ffmpeg: Any, tmp_path: Path) -> None:
    async def hold(_number: int) -> None:
        await asyncio.sleep(0.06)  # takes 1.5 pictures of time

    seen = read_live(tmp_path, fake_ffmpeg, hold)
    assert max(age for _number, age, _key in seen) < 0.7
    for before, after in itertools.pairwise(seen):
        assert after[2] or after[0] == before[0] + 1  # never a gap without a keyframe
        assert after[0] - before[0] <= 25


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_ffmpeg_understands_the_filter_for_late_pictures(tmp_path: Path) -> None:
    stream = CameraStream(settings(width=320, height=240))
    stream.device = "/dev/video0"
    [command] = stream._commands("", "libx264", 300)
    start = command.index("-analyzeduration")
    end = command.index("/dev/video0") + 1
    command[start:end] = ["-f", "lavfi", "-t", "1", "-i", "testsrc2=size=640x360:rate=25"]
    result = subprocess.run(command, capture_output=True, timeout=20, check=False)
    assert result.stderr == b""
    frames = split_avi(bytearray(result.stdout))
    assert len(frames) == 25
    assert [index for index, data in enumerate(frames) if 5 in inspect_h264(data)[0]] == [0]


@pytest.mark.parametrize(
    ("card", "name"),
    [
        ("HP 325 FHD Webcam: HP 325 FHD W", "HP 325 FHD Webcam"),
        ("UVC Camera (046d:081d)", "UVC Camera (046d:081d)"),
        ("Arducam: Left", "Arducam: Left"),
    ],
)
def test_camera_names(card: str, name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def answer(_descriptor: int, _request: int, buffer: bytearray) -> None:
        buffer[:48] = b"uvcvideo".ljust(16, b"\0") + card.encode().ljust(32, b"\0")
        struct.pack_into("II", buffer, 84, 0x84A00001, 0x04200001)

    monkeypatch.setattr(camera_module.fcntl, "ioctl", answer)
    assert camera_module._camera_name("/dev/null") == name
