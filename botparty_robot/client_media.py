"""Publishes the cameras and the microphone to the video server.

This is everything the client needs:

    media = Media(config.cameras, config.microphone)
    await media.run(url, token)          # until the connection ends; cancel it to stop
    media.set_policy(bitrate, camera)    # limit and selected camera from the server
    media.restart()                      # "restart video" from the dashboard
    media.connected, media.frames, media.status()

A missing camera never raises. It is logged once and tried again.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from livekit import rtc
from livekit.rtc.participant import PublishTrackError

from .audio import FRAME_SAMPLES, SAMPLE_RATE, MicrophoneError, microphone_frames
from .camera import CameraError, CameraStream
from .redaction import redact_text

if TYPE_CHECKING:
    from .config import CameraConfig

logger = logging.getLogger("botparty.media")
# The library reports every retry; the client says the same once and in plain words.
logging.getLogger("livekit").setLevel(logging.CRITICAL)

MAX_WAIT_SECONDS = 30.0
PUBLISH_TIMEOUT_SECONDS = 15.0
DELIVERY_TIMEOUT_SECONDS = 12.0
STUCK_TIMEOUT_SECONDS = 5.0
OLD_SERVER = "The video server refused the video. It must be LiveKit v1.14 or newer."
BLOCKED = "The video does not get through to the server. A firewall may be blocking it."


class _Refused(Exception):
    """The video server does not take the track. The text is meant for the user."""


async def _publish(room: rtc.Room, track: Any, options: rtc.TrackPublishOptions) -> str:
    publication = await asyncio.wait_for(
        room.local_participant.publish_track(track, options), PUBLISH_TIMEOUT_SECONDS
    )
    return publication.sid


class _Camera:
    def __init__(self, settings: CameraConfig, taken: Sequence[str]) -> None:
        self.settings = settings
        self.stream = CameraStream(settings, taken)
        self.bitrate = settings.bitrate
        self.wanted = asyncio.Event()
        self.wake = asyncio.Event()
        self.state = "off"
        self.error: str | None = None
        self.frames = 0
        self._source: rtc.EncodedVideoSource | None = None
        self._track: rtc.LocalVideoTrack | None = None
        self._sid: str | None = None
        self._delivered = False
        self._next_check = 0.0
        self._last_timestamp = 0
        self._packets = 0
        self._progress_at = 0.0
        self.connection_stuck = asyncio.Event()

    def restart(self) -> None:
        self.wake.set()
        self.stream.stop()

    def select(self, wanted: bool) -> None:
        if wanted == self.wanted.is_set():
            return
        if wanted:
            self.wanted.set()
        else:
            self.wanted.clear()
            self.restart()

    async def run_once(self, room: rtc.Room) -> None:
        """Send pictures until someone calls ``restart()`` or the camera fails."""
        if not self.wanted.is_set():
            await self.close(room)
            self.state, self.error = "off", None
            await self.wanted.wait()
        self.state = "starting"
        async with contextlib.aclosing(self.stream.frames(self.bitrate)) as frames:
            async for data, keyframe in frames:
                if self._source is None:
                    await self._open(room)
                self._send(data, keyframe)
                await self._check_delivery()
                if self._delivered and self.state != "live":
                    self._set_live()

    async def _open(self, room: rtc.Room) -> None:
        settings = self.settings
        source = rtc.EncodedVideoSource(settings.width, settings.height)
        name = "camera" if settings.id == "front" else f"camera.{settings.id}"
        track = rtc.LocalVideoTrack.create_video_track(name, source)
        options = rtc.TrackPublishOptions(
            source=rtc.TrackSource.SOURCE_CAMERA,
            video_codec=rtc.VideoCodec.H264,
            video_encoder=rtc.VideoEncoderBackend.ENCODER_BACKEND_PRE_ENCODED,
            simulcast=False,
        )
        try:
            self._sid = await _publish(room, track, options)
        except (PublishTrackError, TimeoutError) as exc:
            logger.debug("Publishing failed: %s", redact_text(str(exc)))
            raise _Refused(OLD_SERVER) from None
        self._source, self._track = source, track
        self._progress_at = self._next_check = time.monotonic()
        self._delivered = False
        self._packets = 0

    async def _check_delivery(self) -> None:
        """See whether packets leave.

        An old server accepts the track and then silently drops the video, and after a longer
        outage the library can stay stuck although the network is back.
        """
        now = time.monotonic()
        if now < self._next_check or self._track is None:
            return
        self._next_check = now + (1.0 if self._delivered else 0.5)
        stats: list[Any] = []
        with contextlib.suppress(Exception):  # no statistics count as not delivered
            stats = await asyncio.wait_for(self._track.get_stats(), 2)
        outgoing = [item.outbound_rtp for item in stats if item.HasField("outbound_rtp")]
        packets = sum(item.sent.packets_sent for item in outgoing)
        if packets != self._packets or (self._delivered and not outgoing):
            self._packets, self._progress_at = packets, now
            self._delivered = True
        elif self._delivered and now - self._progress_at > STUCK_TIMEOUT_SECONDS:
            self.connection_stuck.set()
        elif not self._delivered and now - self._progress_at > DELIVERY_TIMEOUT_SECONDS:
            raise _Refused(BLOCKED if outgoing else OLD_SERVER)

    def _set_live(self) -> None:
        self.state, self.error = "live", None
        logger.info(
            "Camera %s is live: %s, %s at %d fps, %d kbit/s, %s",
            *(self.settings.id, self.stream.device, self.stream.size, self.settings.fps),
            *(self.bitrate, self.stream.encoder),
        )

    def _send(self, data: bytes, keyframe: bool) -> None:
        assert self._source is not None
        self._last_timestamp = max(self._last_timestamp + 1, time.monotonic_ns() // 1000)
        kind = rtc.EncodedFrameType
        self._source.capture_frame(
            rtc.EncodedVideoFrame(
                data=data,
                width=self.settings.width,
                height=self.settings.height,
                codec=rtc.VideoCodec.H264,
                frame_type=kind.ENCODED_FRAME_KEY if keyframe else kind.ENCODED_FRAME_DELTA,
                timestamp_us=self._last_timestamp,
            )
        )
        self.frames += self._delivered

    async def close(self, room: rtc.Room) -> None:
        """Take the track away, so viewers do not look at a frozen picture."""
        sid, source = self._sid, self._source
        self._sid = self._source = self._track = None
        if sid is not None and room.isconnected():
            with contextlib.suppress(Exception):
                await asyncio.wait_for(room.local_participant.unpublish_track(sid), 3)
        if source is not None:
            await source.aclose()


class _Microphone:
    def __init__(self, device: str) -> None:
        self.device = device
        self.wake = asyncio.Event()
        self.error: str | None = None
        self._sid: str | None = None

    async def run_once(self, room: rtc.Room) -> None:
        source: rtc.AudioSource | None = None
        async with contextlib.aclosing(microphone_frames(self.device)) as frames:
            async for data in frames:
                if source is None:
                    source = rtc.AudioSource(SAMPLE_RATE, 1, queue_size_ms=200)
                    track = rtc.LocalAudioTrack.create_audio_track("microphone", source)
                    options = rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
                    self._sid = await _publish(room, track, options)
                    self.error = None
                    logger.info("Microphone is live")
                await source.capture_frame(rtc.AudioFrame(data, SAMPLE_RATE, 1, FRAME_SAMPLES))

    async def close(self, room: rtc.Room) -> None:
        sid, self._sid = self._sid, None
        if sid is not None and room.isconnected():
            with contextlib.suppress(Exception):
                await asyncio.wait_for(room.local_participant.unpublish_track(sid), 3)


class Media:
    def __init__(self, cameras: Sequence[CameraConfig], microphone: str = "off") -> None:
        fixed = [camera.device for camera in cameras if camera.device != "auto"]
        self._cameras = [_Camera(camera, fixed) for camera in cameras if camera.device != "off"]
        self._microphone = None if microphone == "off" else _Microphone(microphone)
        self._problem: str | None = None
        self.connected = False
        self.set_policy(None, None)

    @property
    def frames(self) -> int:
        """Pictures that reached the video server since the start."""
        return sum(camera.frames for camera in self._cameras)

    def status(self) -> list[dict[str, Any]]:
        """One entry per camera. ``state`` is off, starting, live or error."""
        return [
            {
                "id": camera.settings.id,
                "label": camera.settings.label,
                "state": camera.state,
                "error": camera.error,
                "frames": camera.frames,
                "encoder": camera.stream.encoder,
            }
            for camera in self._cameras
        ]

    def set_policy(self, bitrate: int | None, active_camera: str | None) -> None:
        """Apply the server's bitrate limit (kbit/s) and the camera the viewers selected."""
        ids = [camera.settings.id for camera in self._cameras]
        active = active_camera if active_camera in ids else next(iter(ids), None)
        for camera in self._cameras:
            settings = camera.settings
            camera.select(not settings.on_demand or settings.id == active)
            wanted = min(bitrate or settings.bitrate, settings.bitrate)
            if wanted != camera.bitrate:
                camera.bitrate = wanted
                camera.restart()

    def restart(self) -> None:
        for camera in self._cameras:
            camera.restart()

    async def run(self, url: str, token: str) -> None:
        """Publish until the connection ends for good. Then a new token is needed."""
        if not self._cameras and self._microphone is None:
            await asyncio.Event().wait()
        room = rtc.Room()
        ended = asyncio.Event()
        reasons: list[Any] = []
        for camera in self._cameras:
            camera.connection_stuck = ended

        @room.on("disconnected")
        def on_disconnected(reason: Any = None) -> None:
            reasons.append(reason)
            ended.set()

        workers: list[asyncio.Task[None]] = []
        try:
            try:
                await room.connect(url, token, rtc.RoomOptions(auto_subscribe=False))
            except rtc.ConnectError as exc:
                logger.debug("Video connection failed: %s", redact_text(str(exc)))
                self._report(f"Cannot reach the video server at {url}. Trying again.")
                return
            self.connected = True
            if self._problem is not None:
                logger.info("The video server is reachable again")
                self._problem = None
            sources: list[_Camera | _Microphone] = [*self._cameras]
            if self._microphone is not None:
                sources.append(self._microphone)
            workers = [asyncio.create_task(_keep_running(source, room)) for source in sources]
            await ended.wait()
            if reasons[:1] == [rtc.DisconnectReason.DUPLICATE_IDENTITY]:
                self._report("This robot is running twice. The other one took over the video.")
            else:
                self._report("The video connection was lost. Connecting again.")
        finally:
            self.connected = False
            for worker in workers:
                worker.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            with contextlib.suppress(Exception):
                await asyncio.wait_for(room.disconnect(), 5)

    def _report(self, problem: str) -> None:
        if problem != self._problem:
            logger.warning("%s", problem)
        self._problem = problem


async def _keep_running(source: _Camera | _Microphone, room: rtc.Room) -> None:
    """Start a camera or the microphone again whenever it stops."""
    wait = 0.0
    try:
        while True:
            source.wake.clear()
            started = time.monotonic()
            try:
                await source.run_once(room)
                continue  # a planned restart: the track stays
            except (CameraError, MicrophoneError, _Refused) as exc:
                problem = str(exc)
            except Exception as exc:
                problem = redact_text(f"{type(exc).__name__}: {exc}")
            if problem != source.error:
                logger.warning("%s", problem)
            source.error = problem
            if isinstance(source, _Camera):
                source.state = "error"
            await source.close(room)
            stable = time.monotonic() - started > MAX_WAIT_SECONDS
            wait = 2.0 if stable else min(max(2.0, wait * 2), MAX_WAIT_SECONDS)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(source.wake.wait(), wait)
    finally:
        await source.close(room)
        if isinstance(source, _Camera):
            source.state = "off"
