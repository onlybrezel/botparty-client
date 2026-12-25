"""Publishes the cameras and the microphone to the video server.

This is everything the client needs:

    media = Media(config.cameras, config.microphone)
    await media.run(url, token)          # until the connection ends; cancel it to stop
    media.set_policy(bitrate, camera)    # what the owner chose on the website
    media.restart()                      # "restart video" from the dashboard
    media.connected, media.frames, media.report()

A missing camera never raises. It is logged once and tried again.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from livekit import rtc
from livekit.rtc.participant import PublishTrackError

from .audio import FRAME_SAMPLES, SAMPLE_RATE, MicrophoneError, microphone_frames
from .camera import PICTURES, CameraError, CameraStream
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
MEASURE_SECONDS = 5.0
REST_AFTER_SECONDS = 60.0
OLD_SERVER = "The video server refused the video. It must be LiveKit v1.14 or newer."
BLOCKED = "The video does not get through to the server. A firewall may be blocking it."


class _Refused(Exception):
    """The video server does not take the track. The text is meant for the user."""


async def _publish(room: rtc.Room, track: Any, options: rtc.TrackPublishOptions) -> str:
    publication = await asyncio.wait_for(
        room.local_participant.publish_track(track, options), PUBLISH_TIMEOUT_SECONDS
    )
    return publication.sid


def _is_watched(room: rtc.Room) -> bool:
    """Cameras from OBS are in the room too, but they are named robot-... and watch nothing."""
    viewers = (name for name in room.remote_participants if not name.startswith("robot-"))
    return room.is_recording or any(viewers)


class _Source:
    """What a camera and the microphone have in common: both can be wanted or not."""

    def __init__(self) -> None:
        self.wanted = asyncio.Event()
        self.wake = asyncio.Event()
        self.error: str | None = None
        self.resting = False  # because nobody is watching
        self._selected = False

    @property
    def live(self) -> bool:
        raise NotImplementedError

    def stop_stream(self) -> None:
        raise NotImplementedError

    def select(self, selected: bool) -> None:
        self._selected = selected
        self._update()

    def rest(self, resting: bool) -> None:
        # One that does not work keeps trying, so that the owner sees when it does.
        if resting and not self.resting and not self.live:
            return
        self.resting = resting
        self._update()

    def _update(self) -> None:
        wanted = self._selected and not self.resting
        if wanted == self.wanted.is_set():
            return
        if wanted:
            self.wanted.set()
        else:
            self.wanted.clear()
            self.restart()

    def restart(self) -> None:
        self.wake.set()
        self.stop_stream()


class _Camera(_Source):
    def __init__(self, settings: CameraConfig, taken: Sequence[str]) -> None:
        super().__init__()
        self.settings = settings
        self._taken = taken
        self._picture: str | None = None
        self.stream = CameraStream(settings, taken)
        self.bitrate = settings.bitrate
        self.state = "off"
        self.frames = 0
        self._source: rtc.EncodedVideoSource | None = None
        self._track: rtc.LocalVideoTrack | None = None
        self._sid: str | None = None
        self._size = ""
        self._measured_from: tuple[float, int, int] | None = None
        self._delivered = False
        self._next_check = 0.0
        self._last_timestamp = 0
        self._packets = 0
        self._progress_at = 0.0
        self.connection_stuck = asyncio.Event()

    @property
    def live(self) -> bool:
        return self.state == "live"

    def stop_stream(self) -> None:
        self.stream.stop()

    def configure(self, picture: str | None, limit: int | None) -> None:
        """Use the picture from the website, or the robot's own settings with a limit."""
        old = self.stream
        if picture not in PICTURES:
            picture = None
        changed = picture != self._picture
        if picture is None:
            bitrate = min(limit or self.settings.bitrate, self.settings.bitrate)
            if changed:
                self.stream = CameraStream(self.settings, self._taken)
        else:
            width, height, fps, bitrate = PICTURES[picture]
            if changed:
                settings = replace(self.settings, width=width, height=height, fps=fps)
                self.stream = CameraStream(settings, self._taken, closest=True)
        if changed or bitrate != self.bitrate:
            self._picture, self.bitrate = picture, bitrate
            self.wake.set()
            old.stop()

    def report(self) -> dict[str, Any]:
        """What the website shows about this camera."""
        settings = self.stream.settings
        result: dict[str, Any] = {
            "id": self.settings.id,
            "label": self.settings.label,
            "state": self.state,
            "width": settings.width,
            "height": settings.height,
            "targetFps": settings.fps,
        }
        if self.resting:
            result["paused"] = True
        if self.error:
            result["error"] = redact_text(self.error)[:200]
        if self.state == "live" and self._measured_from is not None:
            since, frames, damaged = self._measured_from
            seconds = time.monotonic() - since
            if seconds >= MEASURE_SECONDS:
                good, bad = self.frames - frames, self.stream.damaged - damaged
                result["fps"] = round(good / seconds, 1)
                if self.stream.counts_damage:
                    result["damagedPercent"] = round(100 * bad / max(1, good + bad))
                if seconds >= 2 * MEASURE_SECONDS:
                    self._start_measuring()
        return result

    def _start_measuring(self) -> None:
        self._measured_from = time.monotonic(), self.frames, self.stream.damaged

    async def run_once(self, room: rtc.Room) -> None:
        """Send pictures until someone calls ``restart()`` or the camera fails."""
        if not self.wanted.is_set():
            await self.close(room)
            self.state, self.error = "off", None
            await self.wanted.wait()
        self.state = "starting"
        stream = self.stream  # configure() can replace it at any time
        async with contextlib.aclosing(stream.frames(self.bitrate)) as frames:
            async for data, keyframe in frames:
                if self._source is not None and self._size != stream.size:
                    await self.close(room)  # a track keeps the size it was published with
                if self._source is None:
                    await self._open(room, stream)
                self._send(data, keyframe, stream)
                await self._check_delivery()
                if self._delivered and self.state != "live":
                    self._set_live()

    async def _open(self, room: rtc.Room, stream: CameraStream) -> None:
        settings = stream.settings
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
            await source.aclose()
            raise _Refused(BLOCKED if isinstance(exc, TimeoutError) else OLD_SERVER) from None
        self._source, self._track, self._size = source, track, stream.size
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
            logger.info(
                "Camera %s: nothing was sent for %d s", self.settings.id, STUCK_TIMEOUT_SECONDS
            )
            self.connection_stuck.set()
        elif not self._delivered and now - self._progress_at > DELIVERY_TIMEOUT_SECONDS:
            raise _Refused(BLOCKED if outgoing else OLD_SERVER)

    def _set_live(self) -> None:
        self.state, self.error = "live", None
        self._start_measuring()
        logger.info(
            "Camera %s is live: %s, %s at %d fps, %d kbit/s, %s",
            *(self.settings.id, self.stream.device, self.stream.size, self.stream.settings.fps),
            *(self.bitrate, self.stream.encoder),
        )

    def _send(self, data: bytes, keyframe: bool, stream: CameraStream) -> None:
        assert self._source is not None
        self._last_timestamp = max(self._last_timestamp + 1, time.monotonic_ns() // 1000)
        kind = rtc.EncodedFrameType
        self._source.capture_frame(
            rtc.EncodedVideoFrame(
                data=data,
                width=stream.settings.width,
                height=stream.settings.height,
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


class _Microphone(_Source):
    def __init__(self, device: str) -> None:
        super().__init__()
        self.device = device
        self._sid: str | None = None
        self._stopping = False

    @property
    def live(self) -> bool:
        return self._sid is not None

    def stop_stream(self) -> None:
        self._stopping = True

    async def run_once(self, room: rtc.Room) -> None:
        await self.close(room)
        await self.wanted.wait()
        self._stopping = False
        source: rtc.AudioSource | None = None
        async with contextlib.aclosing(microphone_frames(self.device)) as frames:
            async for data in frames:
                if self._stopping:
                    return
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
        if self._microphone is not None:
            self._microphone.select(True)
        self._problem: str | None = None
        self.connected = False
        self.set_policy(None, None)

    @property
    def frames(self) -> int:
        """Pictures that reached the video server since the start."""
        return sum(camera.frames for camera in self._cameras)

    def report(self) -> list[dict[str, Any]]:
        """One entry per camera. ``state`` is off, starting, live or error."""
        return [camera.report() for camera in self._cameras]

    def set_policy(
        self,
        bitrate: int | None,
        active_camera: str | None,
        pictures: Mapping[str, str] | None = None,
        only_active: bool = False,
        efficiency_mode: bool = True,
    ) -> None:
        """Apply what the owner chose on the website.

        The bitrate (kbit/s) is a limit for cameras without a picture of their own.
        """
        self._efficiency_mode = efficiency_mode
        ids = [camera.settings.id for camera in self._cameras]
        active = active_camera if active_camera in ids else next(iter(ids), None)
        for camera in self._cameras:
            name = camera.settings.id
            camera.select(name == active or not only_active)
            camera.configure((pictures or {}).get(name), bitrate)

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

        people_changed = asyncio.Event()
        for event in ("participant_connected", "participant_disconnected"):
            room.on(event, lambda _participant: people_changed.set())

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
            workers = [asyncio.create_task(_keep_running(source, room)) for source in self._sources]
            workers.append(asyncio.create_task(self._rest_while_alone(room, people_changed)))
            await ended.wait()
            if reasons[:1] == [rtc.DisconnectReason.DUPLICATE_IDENTITY]:
                self._report("This robot is running twice. The other one took over the video.")
            else:
                if reasons and reasons[0] is not None:
                    reason = rtc.DisconnectReason.Name(reasons[0])
                    logger.info("The video server ended the connection: %s", reason)
                self._report("The video connection was lost. Connecting again.")
        finally:
            self.connected = False
            for worker in workers:
                worker.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            with contextlib.suppress(Exception):
                await asyncio.wait_for(room.disconnect(), 5)

    @property
    def _sources(self) -> list[_Camera | _Microphone]:
        return [*self._cameras, *([self._microphone] if self._microphone else [])]

    async def _rest_while_alone(self, room: rtc.Room, people_changed: asyncio.Event) -> None:
        """Efficiency mode: pause everything a minute after the last viewer has left."""
        watched_at = time.monotonic()
        resting = False
        for source in self._sources:
            source.rest(False)
        while True:
            people_changed.clear()
            if _is_watched(room) or not self._efficiency_mode:
                watched_at = time.monotonic()
            alone = time.monotonic() - watched_at >= REST_AFTER_SECONDS
            if alone != resting:
                resting = alone
                logger.info(
                    "Nobody is watching, the video rests" if alone else "The video starts again"
                )
            for source in self._sources:
                source.rest(resting)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(people_changed.wait(), 1)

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
