"""Finds a camera and turns its picture into H.264 frames with ffmpeg."""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import logging
import os
import re
import shutil
import struct
import subprocess
import time
from collections.abc import AsyncGenerator, AsyncIterator, Collection
from pathlib import Path
from typing import TYPE_CHECKING

from .process_group import run_sandboxed, spawn_pipeline, stop_process
from .redaction import redact_text

if TYPE_CHECKING:
    from .config import CameraConfig

logger = logging.getLogger("botparty.camera")

NO_PICTURE_SECONDS = 10.0
MAX_KEYFRAME_GAP_SECONDS = 3.0
# Camera chips and codecs of the board. ffmpeg cannot read a picture from them.
_NOT_A_CAMERA = ("bcm2835", "unicam", "rp1", "pisp", "rpi-hevc", "rpivid", "hantro", "rkvdec")
_FFMPEG_NOISE = re.compile(
    r"^(Conversion failed|Exiting normally|Last message repeated|Error opening input|"
    r"Error opening output|Nothing was written|Terminating thread|Task finished|"
    r"Error sending frames|Could not open encoder before EOF|deprecated pixel format)",
    re.IGNORECASE,
)
_working_encoders: dict[str, bool] = {}


class CameraError(Exception):
    """The camera gives no picture. The text is meant for the user."""


def list_cameras() -> list[tuple[str, str]]:
    """Every USB or V4L2 camera as (stable device path, name)."""
    names = [str(path) for path in sorted(Path("/dev/v4l/by-id").glob("*"))]
    numbered = [path for path in Path("/dev").glob("video*") if path.name[5:].isdigit()]
    names += [str(path) for path in sorted(numbered, key=lambda path: int(path.name[5:]))]
    cameras: dict[str, tuple[str, str]] = {}
    for device in names:
        real = os.path.realpath(device)
        if real not in cameras and (name := _camera_name(device)) is not None:
            cameras[real] = (device, name)
    return list(cameras.values())


def _camera_name(device: str) -> str | None:
    """Ask the driver for the name. None if this device takes no pictures."""
    answer = bytearray(104)  # struct v4l2_capability
    try:
        descriptor = os.open(device, os.O_RDWR | os.O_NONBLOCK)
        try:
            fcntl.ioctl(descriptor, 0x80685600, answer)  # VIDIOC_QUERYCAP
        finally:
            os.close(descriptor)
    except PermissionError:
        return Path(device).name  # exists; opening it gives the right message later
    except OSError:
        return None
    driver, card = answer[:16].split(b"\0")[0], answer[16:48].split(b"\0")[0]
    all_flags, own_flags = struct.unpack_from("II", answer, 84)
    flags = own_flags if all_flags & 0x80000000 else all_flags
    captures = flags & 0x1001  # single or multi planar capture
    both_ways = flags & 0xC000  # a codec, not a camera
    if not captures or both_ways or driver.decode(errors="replace").startswith(_NOT_A_CAMERA):
        return None
    # Webcams repeat their name: "HD Webcam C270: HD Webcam C270"
    name = card.decode("utf-8", errors="replace").split(":")[0].strip()
    return name or Path(device).name


def has_pi_camera() -> bool:
    """True if a ribbon cable camera answers."""
    tool = shutil.which("rpicam-hello") or shutil.which("libcamera-hello")
    if tool is None:
        return False
    try:
        result = run_sandboxed([tool, "--list-cameras"], timeout=10, capture_output=True, text=True)
    except (OSError, subprocess.SubprocessError):
        return False
    return re.search(r"^\s*0 : ", result.stdout + result.stderr, re.MULTILINE) is not None


def find_camera(device: str, taken: Collection[str] = ()) -> str:
    """Turn the setting into a device path, "pi" or "test"."""
    if device in {"pi", "test"}:
        return device
    if device != "auto":
        if os.path.exists(device):
            return device
        found = ", ".join(f"{path} ({name})" for path, name in list_cameras())
        raise CameraError(f"No camera at {device}." + (f" Found: {found}." if found else ""))
    used = {os.path.realpath(path) for path in taken}
    for path, _name in list_cameras():
        if os.path.realpath(path) not in used:
            return path
    if "pi" not in taken and has_pi_camera():
        return "pi"
    raise CameraError("No camera found. Check the cable.")


def _camera_formats(device: str) -> dict[str, str]:
    """The formats a camera offers, for example {"mjpeg": "640x480 1280x720"}."""
    try:
        result = run_sandboxed(
            ["ffmpeg", "-hide_banner", "-f", "v4l2", "-list_formats", "all", "-i", device],
            timeout=10,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    lines = re.findall(
        r"(?:Raw|Compressed)\s*:\s*(\S+)\s*:.*?:\s*(\d.*|\{.*)$", result.stderr, re.M
    )
    return dict(lines)


def _encoder_works(encoder: str, size: str, fps: int) -> bool:
    """Encode a few pictures: many boards list an encoder that they do not have."""
    if encoder not in _working_encoders:
        source = f"testsrc2=size={size}:rate={fps}"
        command = ["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", source]
        command += ["-frames:v", "10", "-pix_fmt", "yuv420p", "-c:v", encoder, "-f", "null", "-"]
        try:
            _working_encoders[encoder] = run_sandboxed(command, timeout=10).returncode == 0
        except (OSError, subprocess.SubprocessError):
            _working_encoders[encoder] = False
    return _working_encoders[encoder]


class CameraStream:
    """One camera. ``frames()`` runs until the picture stops or ``stop()`` is called."""

    def __init__(self, settings: CameraConfig, taken: Collection[str] = ()) -> None:
        self.settings = settings
        self.device = settings.device
        self.encoder = ""
        self._taken = taken
        self._encode_always = False  # the camera's own H.264 turned out to be unusable
        self._process: asyncio.subprocess.Process | None = None
        self._stopping = False

    @property
    def size(self) -> str:
        return f"{self.settings.width}x{self.settings.height}"

    def _choose(self) -> tuple[str, str]:
        """Pick device, input format and encoder. Runs in a thread, it asks the hardware."""
        if shutil.which("ffmpeg") is None:
            raise CameraError("ffmpeg is not installed. Run: sudo apt install ffmpeg")
        self.device = find_camera(self.settings.device, self._taken)
        wanted = self.settings.encoder
        input_format = {"MJPG": "mjpeg", "YUYV": "yuyv422", "H264": "h264"}.get(
            self.settings.fourcc or "", ""
        )
        if self.device not in {"pi", "test"} and not input_format:
            formats = _camera_formats(self.device)
            own_h264 = self.size in formats.get("h264", "").split()
            if wanted == "copy" or (wanted == "auto" and own_h264 and not self._encode_always):
                return "h264", "copy"
            input_format = "mjpeg" if "mjpeg" in formats else ""
        if input_format == "h264" and wanted == "auto" and not self._encode_always:
            return input_format, "copy"
        if wanted != "auto":
            return input_format, wanted
        hardware = _encoder_works("h264_v4l2m2m", self.size, self.settings.fps)
        return input_format, "h264_v4l2m2m" if hardware else "libx264"

    def _commands(self, input_format: str, encoder: str, bitrate: int) -> list[list[str]]:
        width, height = str(self.settings.width), str(self.settings.height)
        fps = str(self.settings.fps)
        commands = []
        ffmpeg = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer"]
        ffmpeg += ["-flags", "low_delay"]
        if self.device == "test":
            ffmpeg += ["-re", "-f", "lavfi", "-i", f"testsrc2=size={self.size}:rate={fps}"]
        elif self.device == "pi":
            tool = shutil.which("rpicam-vid") or shutil.which("libcamera-vid")
            if tool is None:
                raise CameraError("rpicam-vid is not installed. Run: sudo apt install rpicam-apps")
            pi = [tool, "--verbose=0", "-t", "0", "--nopreview", "--codec", "yuv420"]
            pi += ["--width", width, "--height", height, "--framerate", fps, "--flush", "-o", "-"]
            commands.append(pi)
            ffmpeg += ["-f", "rawvideo", "-pixel_format", "yuv420p", "-video_size", self.size]
            ffmpeg += ["-framerate", fps, "-i", "pipe:0"]
        else:
            ffmpeg += ["-analyzeduration", "0", "-probesize", "32", "-f", "v4l2"]
            ffmpeg += ["-thread_queue_size", "2"]
            if input_format:
                ffmpeg += ["-input_format", input_format]
            ffmpeg += ["-video_size", self.size, "-framerate", fps, "-i", self.device]
        ffmpeg += ["-an", "-fps_mode", "passthrough"]
        if encoder == "copy":
            ffmpeg += ["-c:v", "copy", "-bsf:v", f"setts=ts=N/({fps}*TB)"]
        else:
            fit = f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=fast_bilinear"
            pad = f"pad={width}:{height}:-1:-1,setpts=N/({fps}*TB),format=yuv420p"
            ffmpeg += ["-vf", f"{fit},{pad}", "-c:v", encoder]
            if encoder == "libx264":
                ffmpeg += ["-preset", "ultrafast", "-tune", "zerolatency"]
            rate = f"{bitrate}k"
            ffmpeg += ["-b:v", rate, "-maxrate", rate, "-bufsize", rate, "-g", fps, "-bf", "0"]
        # AVI stores the length before each frame, so a frame is passed on as soon as it is ready.
        ffmpeg += ["-flush_packets", "1", "-f", "avi", "pipe:1"]
        commands.append(ffmpeg)
        return commands

    async def frames(self, bitrate: int) -> AsyncGenerator[tuple[bytes, bool]]:
        """Yield (H.264 frame, is keyframe), starting with a keyframe."""
        self._stopping = False
        input_format, self.encoder = await asyncio.to_thread(self._choose)
        if self._stopping:
            return
        commands = self._commands(input_format, self.encoder, bitrate)
        process = await spawn_pipeline(commands)
        self._process = process
        assert process.stdout is not None and process.stderr is not None
        errors: list[str] = []
        error_reader = asyncio.create_task(_collect_errors(process.stderr, errors))
        failure = ""
        count = 0
        try:
            async for frame in self._usable_frames(read_avi(process.stdout), bitrate):
                count += 1
                yield frame
        except TimeoutError:
            failure = f"Camera {self.device} sends no picture."
        finally:
            await stop_process(process)
            self._process = None
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(error_reader, 1)
        if self._stopping:
            return
        if self.encoder == "h264_v4l2m2m" and self.settings.encoder == "auto" and not count:
            _working_encoders[self.encoder] = False  # next time with libx264
        raise CameraError(failure or explain(self.device, errors))

    async def _usable_frames(
        self, frames: AsyncIterator[bytes], bitrate: int
    ) -> AsyncGenerator[tuple[bytes, bool]]:
        headers = b""
        started = last_keyframe = time.monotonic()
        received = 0
        while True:
            try:
                async with asyncio.timeout(NO_PICTURE_SECONDS):
                    data = await anext(frames)
            except StopAsyncIteration:
                return
            kinds, picture_start = inspect_h264(data)
            keyframe = 5 in kinds
            now = time.monotonic()
            if 7 in kinds:
                headers = data[:picture_start]
            elif keyframe:
                data = headers + data  # viewers who join later need these too
            if keyframe and headers:
                last_keyframe = now
            received += len(data)
            if self.encoder == "copy" and self.settings.encoder == "auto":
                seconds = now - started
                too_much = seconds > 5 and received * 8 / 1000 / seconds > bitrate * 1.5
                if too_much or now - last_keyframe > MAX_KEYFRAME_GAP_SECONDS:
                    logger.info("The H.264 of camera %s does not fit, encoding it", self.device)
                    self._encode_always = True
                    self.stop()
                    return
            if headers and (keyframe or last_keyframe != started):
                yield data, keyframe

    def stop(self) -> None:
        """End ``frames()`` without an error."""
        self._stopping = True
        if self._process is not None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(self._process.pid, 9)


async def _collect_errors(stream: asyncio.StreamReader, lines: list[str]) -> None:
    while chunk := await stream.read(4096):
        text = ("".join(lines) + chunk.decode("utf-8", errors="replace"))[-8192:]
        lines[:] = text.splitlines(keepends=True)


async def read_avi(stream: asyncio.StreamReader) -> AsyncGenerator[bytes]:
    """Split ffmpeg's endless AVI into its frames."""
    try:
        await stream.readuntil(b"movi")
        while True:
            header = await stream.readexactly(8)
            size = int.from_bytes(header[4:], "little")
            data = await stream.readexactly(size + size % 2)
            if header[:4] == b"00dc" and size:
                yield data[:size]
    except asyncio.IncompleteReadError:
        return


def inspect_h264(data: bytes) -> tuple[set[int], int]:
    """The NAL types of a frame and where the picture itself starts."""
    kinds: set[int] = set()
    position = data.find(b"\0\0\1")
    while 0 <= position < len(data) - 3:
        kind = data[position + 3] & 31
        kinds.add(kind)
        if kind in {1, 5}:
            start = position - 1 if position and data[position - 1] == 0 else position
            return kinds, start
        position = data.find(b"\0\0\1", position + 3)
    return kinds, len(data)


def explain(device: str, errors: list[str]) -> str:
    """One plain sentence from ffmpeg's or rpicam-vid's output."""
    text = "".join(errors)
    camera = "The Pi camera" if device == "pi" else f"Camera {device}"
    lowered = text.lower()
    if "resource busy" in lowered or "in use by another process" in lowered:
        return f"{camera} is in use by another program."
    if "permission denied" in lowered:
        return f"No permission for {device}. Add the robot's user to the group video."
    if "no cameras available" in lowered:
        return "No Pi camera found. Check the ribbon cable."
    if "no such device" in lowered or "no such file" in lowered:
        return f"{camera} was unplugged."
    lines = [re.sub(r"^(\[[^\]]*\]\s*)+", "", line).strip() for line in text.splitlines()]
    useful = [line for line in lines if line and not _FFMPEG_NOISE.match(line)]
    detail = f" {redact_text(useful[-1])[:200]}" if useful else ""
    return f"{camera} stopped.{detail}"
