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
import time
from collections.abc import AsyncGenerator, Collection
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from .process_group import run_program, spawn_pipeline, stop_process
from .redaction import redact_text

if TYPE_CHECKING:
    from .config import CameraConfig

logger = logging.getLogger("botparty.camera")

NO_PICTURE_SECONDS = 10.0
OUTPUT_BUFFER_BYTES = 1 << 20  # several seconds, so that the encoder never waits for us
MAX_WAITING_SECONDS = 0.2  # older pictures are skipped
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
# The choices on the website: largest width and height, pictures per second, kbit/s
PICTURES = {
    "DATA_SAVER": (640, 360, 20, 500),
    "SMOOTH": (864, 480, 30, 2500),
    "BALANCED": (1280, 720, 25, 2000),
    "SHARP": (1920, 1080, 30, 5000),
}


class CameraError(Exception):
    """The camera gives no picture. The text is meant for the user."""


NUMBERED = "/dev/video"  # these numbers can change with every start


def list_cameras() -> list[tuple[str, str]]:
    """Every USB or V4L2 camera as (stable device path, name).

    The name by ID follows a camera to another socket. Two equal cameras without a serial number
    share one ID, so then the name of the socket is used.
    """
    cameras = _cameras_from("by-id")
    if any(device.startswith(NUMBERED) for device, _name in cameras):
        return _cameras_from("by-path")
    return cameras


def _cameras_from(folder: str) -> list[tuple[str, str]]:
    names = [str(path) for path in sorted(Path("/dev/v4l", folder).glob("*"))]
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
    # Webcams repeat their name, often cut off: "HD Webcam C270: HD Webcam C2"
    name, _, rest = card.decode("utf-8", errors="replace").strip().partition(": ")
    if not name.startswith(rest):
        name = f"{name}: {rest}"
    return name or Path(device).name


def has_pi_camera() -> bool:
    """True if a ribbon cable camera answers."""
    tool = shutil.which("rpicam-hello") or shutil.which("libcamera-hello")
    if tool is None:
        return False
    result = run_program(tool, "--list-cameras", timeout=10)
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
    result = run_program(
        *("ffmpeg", "-hide_banner", "-f", "v4l2", "-list_formats", "all", "-i", device), timeout=10
    )
    lines = re.findall(
        r"(?:Raw|Compressed)\s*:\s*(\S+)\s*:.*?:\s*(\d.*|\{.*)$", result.stderr, re.M
    )
    return dict(lines)


def closest_size(offered: str, width: int, height: int) -> tuple[int, int] | None:
    """The largest offered size within the limit. Wide, unless that is much smaller."""
    sizes = [(int(w), int(h)) for w, h in re.findall(r"(\d+)x(\d+)", offered)]
    fitting = [(w, h) for w, h in sizes if w * h <= width * height and w % 2 == h % 2 == 0]
    wide = [(w, h) for w, h in fitting if abs(w / h - 16 / 9) < 0.05]
    largest = max(fitting, key=lambda size: size[0] * size[1], default=None)
    widest = max(wide, key=lambda size: size[0] * size[1], default=None)
    if largest and widest and widest[0] * widest[1] * 2 >= largest[0] * largest[1]:
        return widest
    return largest


def _damage_is_visible() -> bool:
    """False if the kernel drops damaged pictures itself, then nobody can count them."""
    try:
        text = Path("/sys/module/uvcvideo/parameters/nodrop").read_text(encoding="utf-8")
    except OSError:
        return True
    return text.strip() != "0"


def _has_pi_encoder() -> bool:
    """True on a Pi 4 and older. The Pi 5 has no H.264 hardware."""
    for path in Path("/sys/class/video4linux").glob("*/name"):
        with contextlib.suppress(OSError):
            if path.read_text(encoding="utf-8").strip() == "bcm2835-codec-encode":
                return True
    return False


def _is_pi_4() -> bool:
    try:
        model = Path("/proc/device-tree/model").read_text(encoding="utf-8")
    except OSError:
        return False
    return re.search(r"Raspberry Pi (Compute Module )?4", model) is not None


def _encoder_works(encoder: str, size: str, fps: int) -> bool:
    """Encode a few pictures: many boards list an encoder that they do not have."""
    if encoder not in _working_encoders:
        source = f"testsrc2=size={size}:rate={fps}"
        command = ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", source]
        command += ["-frames:v", "10", "-pix_fmt", "yuv420p", "-c:v", encoder, "-f", "null", "-"]
        _working_encoders[encoder] = run_program(*command, timeout=10).returncode == 0
    return _working_encoders[encoder]


class CameraStream:
    """One camera. ``frames()`` runs until the picture stops or ``stop()`` is called."""

    def __init__(
        self, settings: CameraConfig, taken: Collection[str] = (), closest: bool = False
    ) -> None:
        self.settings = settings
        self.damaged = 0  # pictures that broke on the way from the camera
        self.counts_damage = False
        self._clock = 0.0  # wall clock minus monotonic clock at the start of ffmpeg
        self._closest = closest  # width and height are a limit, take what the camera offers
        self.device = settings.device
        self.encoder = ""
        self._choice: tuple[str, str] | None = None  # kept until something goes wrong
        self._taken = taken
        # The camera's own H.264 cannot be turned, or it turned out to be unusable.
        self._encode_always = settings.rotate != 0
        self._process: asyncio.subprocess.Process | None = None
        self._stopping = False
        self._forget_choice = False

    @property
    def size(self) -> str:
        return f"{self.settings.width}x{self.settings.height}"

    def _choose(self) -> tuple[str, str]:
        """Pick device, input format and encoder. Runs in a thread, it asks the hardware."""
        if shutil.which("ffmpeg") is None:
            raise CameraError("ffmpeg is not installed. Run: sudo apt install ffmpeg")
        self.device = find_camera(self.settings.device, self._taken)
        self.counts_damage = self.device not in {"pi", "test"} and _damage_is_visible()
        wanted = self.settings.encoder
        if wanted == "copy" and self.settings.rotate:
            wanted = "auto"
        if self.device == "pi" and self._closest and self.settings.width % 128:
            # A Pi 5 fills up the rows of other widths, and ffmpeg would show stripes.
            width = self.settings.width // 128 * 128
            self.settings = replace(self.settings, width=width, height=width * 9 // 16)
        if self.device == "pi" and wanted in {"auto", "copy"}:
            fits = self.settings.width <= 1920 and self.settings.height <= 1088
            return "", "rpicam" if fits and _has_pi_encoder() else "libx264"
        input_format = {"MJPG": "mjpeg", "YUYV": "yuyv422", "H264": "h264"}.get(
            self.settings.fourcc or "", ""
        )
        formats: dict[str, str] = {}
        if self.device not in {"pi", "test"} and (self._closest or not input_format):
            formats = _camera_formats(self.device)
        if self._closest and formats:
            own = "h264" in formats and wanted in {"auto", "copy"} and not self._encode_always
            offered = formats.get(input_format or ("h264" if own else "mjpeg"))
            offered = offered or " ".join(formats.values())
            if size := closest_size(offered, self.settings.width, self.settings.height):
                self.settings = replace(self.settings, width=size[0], height=size[1])
        if self.device not in {"pi", "test"} and not input_format:
            own_h264 = self.size in formats.get("h264", "").split()
            if wanted == "copy" or (wanted == "auto" and own_h264 and not self._encode_always):
                return "h264", "copy"
            input_format = "mjpeg" if "mjpeg" in formats else ""
        if input_format == "h264" and wanted == "auto" and not self._encode_always:
            return input_format, "copy"
        if wanted != "auto":
            return input_format, wanted
        # ffmpeg keeps five pictures inside the Pi's encoder, that is 0.17 s. A Pi 4 is fast enough
        # to encode 720p itself without this delay.
        small = self.settings.width * self.settings.height <= 1280 * 720
        if small and _is_pi_4():
            return input_format, "libx264"
        hardware = _encoder_works("h264_v4l2m2m", self.size, self.settings.fps)
        return input_format, "h264_v4l2m2m" if hardware else "libx264"

    def _commands(self, input_format: str, encoder: str, bitrate: int) -> list[list[str]]:
        width, height = str(self.settings.width), str(self.settings.height)
        fps = str(self.settings.fps)
        commands = []
        ffmpeg = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "repeat+level+warning"]
        ffmpeg += ["-fflags", "nobuffer", "-flags", "low_delay"]
        if self.device == "test":
            ffmpeg += ["-re", "-f", "lavfi", "-i", f"testsrc2=size={self.size}:rate={fps}"]
        elif self.device == "pi":
            tool = shutil.which("rpicam-vid") or shutil.which("libcamera-vid")
            if tool is None:
                raise CameraError("rpicam-vid is not installed. Run: sudo apt install rpicam-apps")
            pi = [tool, "--verbose=0", "-t", "0", "--nopreview", "--flush", "-o", "-"]
            pi += ["--width", width, "--height", height, "--framerate", fps]
            if self.settings.rotate:
                pi += ["--rotation", str(self.settings.rotate)]
            if encoder == "rpicam":
                pi += ["--codec", "h264", "--profile", "baseline", "--level", "4", "--inline"]
                pi += ["--intra", fps, "--bitrate", f"{bitrate}kbps", "--save-pts", "/dev/stdout"]
                return [pi]
            # rpicam-vid could run libx264 itself, but holds frames back when writing to a pipe.
            commands.append([*pi, "--codec", "yuv420"])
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
            filters = []
            if self.device not in {"pi", "test"}:
                # An encoder that is too slow would stay a second behind the camera: of pictures
                # older than 0.3 s only every fourth is encoded.
                ffmpeg.insert(1, "-copyts")
                self._clock = time.time() - time.monotonic()
                age = f"RTCTIME/1000000-{self._clock:.3f}-T"
                filters.append(f"setpts='if(between({age},0.3,5)*mod(N,4),0/0,PTS)'")
                filters.append("select='not(isnan(pts))'")
            fit = f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=fast_bilinear"
            if self.device != "pi":
                filters += [fit, f"pad={width}:{height}:-1:-1"]
                if self.settings.rotate:
                    filters += ["hflip", "vflip"]
            # One tick per picture. The encoder takes the frame rate from it to spend the bitrate.
            filters += [f"settb=1/{fps}", "setpts=N", "format=yuv420p"]
            ffmpeg += ["-vf", ",".join(filters), "-c:v", encoder]
            if encoder == "libx264":
                ffmpeg += ["-preset", "ultrafast", "-tune", "zerolatency"]
            rate = f"{bitrate}k"
            # A quarter second of buffer keeps keyframes small enough to arrive without a hitch.
            ffmpeg += ["-b:v", rate, "-maxrate", rate, "-bufsize", f"{bitrate // 4}k"]
            ffmpeg += ["-g", fps, "-bf", "0"]
        # AVI stores the length before each frame, so a frame is passed on as soon as it is ready.
        ffmpeg += ["-flush_packets", "1", "-f", "avi", "pipe:1"]
        commands.append(ffmpeg)
        return commands

    async def frames(self, bitrate: int) -> AsyncGenerator[tuple[bytes, bool]]:
        """Yield (H.264 frame, is keyframe), starting with a keyframe."""
        self._stopping = False
        # Asking the camera takes a second, which a viewer would wait for after a pause.
        choice, self._choice = self._choice, None
        input_format, self.encoder = choice or await asyncio.to_thread(self._choose)
        if self._stopping:
            return
        commands = self._commands(input_format, self.encoder, bitrate)
        process = await spawn_pipeline(commands, OUTPUT_BUFFER_BYTES)
        if self._stopping:  # stopped while the programs were starting
            await stop_process(process)
            return
        self._process = process
        assert process.stdout is not None and process.stderr is not None
        errors: list[str] = []
        error_reader = asyncio.create_task(self._collect_errors(process.stderr, errors))
        failure = ""
        count = 0
        try:
            async for frame in self._usable_frames(process.stdout, bitrate):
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
            if count and not self._forget_choice:
                self._choice = input_format, self.encoder
            self._forget_choice = False
            return
        broken = not count and any("h264_v4l2m2m" in line for line in errors)
        if self.encoder == "h264_v4l2m2m" and self.settings.encoder == "auto" and broken:
            _working_encoders[self.encoder] = False  # next time with libx264
        raise CameraError(failure or explain(self.device, errors))

    async def _usable_frames(
        self, stream: asyncio.StreamReader, bitrate: int
    ) -> AsyncGenerator[tuple[bytes, bool]]:
        split = PtsSplitter(self.settings.fps) if self.encoder == "rpicam" else split_avi
        most_waiting = max(2, round(MAX_WAITING_SECONDS * self.settings.fps))
        headers = b""
        started = last_keyframe = time.monotonic()
        received = 0
        need_keyframe = True
        buffer = bytearray()
        while chunk := await _read(stream, NO_PICTURE_SECONDS):
            if self._clock and abs(time.time() - time.monotonic() - self._clock) > 0.2:
                # ffmpeg would take every picture for an old one, or no old one for old.
                logger.info("The clock was set, starting camera %s again", self.device)
                self.stop()
                return
            buffer += chunk
            waiting = split(buffer)
            while len(waiting) > most_waiting and (chunk := await _read(stream, 0.01, b"")):
                buffer += chunk  # we were held up: first see how much there is
                waiting += split(buffer)
            frames = []
            for data in waiting:
                kinds, picture_start = inspect_h264(data)
                if 7 in kinds:
                    headers = data[:picture_start]
                elif 5 in kinds:
                    data = headers + data  # viewers who join later need these too
                if 5 in kinds:
                    last_keyframe = time.monotonic()
                if headers:
                    frames.append((data, 5 in kinds))
                received += len(data)
            if self.encoder == "copy" and self.settings.encoder == "auto":
                now = time.monotonic()
                seconds = now - started
                too_much = seconds > 5 and received * 8 / 1000 / seconds > bitrate * 1.5
                if too_much or now - last_keyframe > MAX_KEYFRAME_GAP_SECONDS:
                    logger.info("The H.264 of camera %s does not fit, encoding it", self.device)
                    self._encode_always = self._forget_choice = True
                    self.stop()
                    return
            if len(waiting) > most_waiting:
                frames = _after_last_keyframe(frames)
                need_keyframe = True
                if len(frames) > most_waiting:
                    frames = []  # still too old, the next keyframe comes within a second
            for data, keyframe in frames:
                if keyframe or not need_keyframe:
                    need_keyframe = False
                    yield data, keyframe

    async def _collect_errors(self, stream: asyncio.StreamReader, lines: list[str]) -> None:
        """Keep the last errors and count the damaged pictures among the warnings."""
        rest = ""
        while chunk := await stream.read(4096):
            *complete, rest = (rest + chunk.decode("utf-8", errors="replace")).split("\n")
            self.damaged += sum("corrupted data" in line for line in complete)
            lines += [f"{line}\n" for line in complete if "[warning]" not in line]
            del lines[:-40]
            rest = rest[-4096:]
        if rest:
            lines.append(rest)

    def stop(self) -> None:
        """End ``frames()`` without an error."""
        self._stopping = True
        if self._process is not None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(self._process.pid, 9)


async def _read(
    stream: asyncio.StreamReader, seconds: float, otherwise: bytes | None = None
) -> bytes:
    """Everything that has arrived. After ``seconds`` give ``otherwise`` or raise TimeoutError."""
    try:
        async with asyncio.timeout(seconds):
            return await stream.read(OUTPUT_BUFFER_BYTES)
    except TimeoutError:
        if otherwise is None:
            raise
        return otherwise


def _after_last_keyframe(frames: list[tuple[bytes, bool]]) -> list[tuple[bytes, bool]]:
    keyframes = [index for index, (_data, keyframe) in enumerate(frames) if keyframe]
    return frames[keyframes[-1] :] if keyframes else []


def split_avi(buffer: bytearray) -> list[bytes]:
    """Take the complete frames out of ffmpeg's endless AVI."""
    frames = []
    position = 0
    if buffer.startswith(b"RIFF"):
        position = buffer.find(b"movi") + 4
        if position < 4:
            return []
    while len(buffer) >= position + 8:
        size = int.from_bytes(buffer[position + 4 : position + 8], "little")
        end = position + 8 + size + size % 2
        if len(buffer) < end:
            break
        if size and buffer.startswith(b"00dc", position):
            frames.append(bytes(buffer[position + 8 : position + 8 + size]))
        position = end
    del buffer[:position]
    return frames


class PtsSplitter:
    """Take the complete frames out of rpicam-vid's output.

    With ``--save-pts /dev/stdout`` a line like ``4033.333`` (milliseconds) follows each frame
    at once, so the end of a frame is known without waiting for the next one.
    """

    _FIRST = b"# timecode format v2\n"
    _END = re.compile(rb"\.\d{3}\n(?=\x00\x00\x00?\x01|\Z)")

    def __init__(self, fps: int) -> None:
        self._half_a_frame = 500 / fps
        self._last = -1000.0

    def __call__(self, buffer: bytearray) -> list[bytes]:
        frames = []
        position = 0
        for match in self._END.finditer(buffer):
            # The last bytes of the picture can look like digits. Time tells them apart.
            start = match.start()
            while start > position and buffer[start - 1 : start].isdigit():
                start -= 1
                milliseconds = float(buffer[start : match.end()])
                if milliseconds >= self._last + self._half_a_frame:
                    break
            else:
                continue  # part of the picture
            self._last = milliseconds
            end = match.end()
            if buffer.endswith(self._FIRST, position, start):
                start -= len(self._FIRST)
            if start > position:
                frames.append(bytes(buffer[position:start]))
            position = end
        del buffer[:position]
        return frames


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
