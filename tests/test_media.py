from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest

import botparty_robot.client_media as media_module
from botparty_robot.camera import CameraError
from botparty_robot.client_media import OLD_SERVER, Media
from botparty_robot.config import CameraConfig


def camera(name: str = "front", **changes: Any) -> Any:
    values = {"id": name, "label": name.title(), "device": "test", "width": 640, "height": 480}
    values |= {"fps": 25, "bitrate": 1200, "fourcc": None, "encoder": "auto"}
    return CameraConfig(**(values | changes))


class FakeTrack:
    delivers = True
    stuck = False
    packets = 0

    async def get_stats(self) -> list[Any]:
        if not self.stuck:
            FakeTrack.packets += 5
        rtp = SimpleNamespace(sent=SimpleNamespace(packets_sent=self.packets))
        entry = SimpleNamespace(HasField=lambda name: name == "outbound_rtp", outbound_rtp=rtp)
        return [entry] if self.delivers else []


class FakeRoom:
    """Remembers which tracks are published."""

    last: FakeRoom

    def __init__(self) -> None:
        FakeRoom.last = self
        self.tracks: dict[str, str] = {}
        self.log: list[str] = []
        self.handlers: dict[str, Any] = {}
        self.local_participant = self
        self.remote_participants: dict[str, Any] = {}
        self.is_recording = False
        self.token = ""

    def on(self, event: str, handler: Any = None) -> Any:
        if handler is not None:
            return self.handlers.setdefault(event, handler)
        return lambda handler: self.handlers.setdefault(event, handler)

    def join(self, name: str) -> None:
        self.remote_participants[name] = object()
        self.handlers["participant_connected"](name)

    def leave(self, name: str) -> None:
        del self.remote_participants[name]
        self.handlers["participant_disconnected"](name)

    async def connect(self, _url: str, token: str, _options: Any) -> None:
        self.token = token

    async def disconnect(self) -> None:
        self.log.append("disconnected")

    def isconnected(self) -> bool:
        return True

    async def publish_track(self, track: Any, _options: Any) -> Any:
        sid = f"T{len(self.log)}"
        self.tracks[sid] = track.name
        self.log.append(f"+{track.name}")
        return SimpleNamespace(sid=sid)

    async def unpublish_track(self, sid: str) -> None:
        self.log.append(f"-{self.tracks.pop(sid)}")


class FakeSource:
    def __init__(self, *_size: int) -> None:
        pass

    def capture_frame(self, _frame: Any) -> bool:
        return True

    async def aclose(self) -> None:
        pass


class FakeStream:
    """Stands for ffmpeg: a picture every millisecond, or the next prepared error."""

    errors: ClassVar[dict[str, list[str]]] = {}
    bitrates: ClassVar[list[tuple[str, int]]] = []

    def __init__(self, settings: Any, _taken: Any, closest: bool = False) -> None:
        self.settings, self.device = settings, settings.device
        self.encoder, self.size = "libx264", f"{settings.width}x{settings.height}"
        self.closest, self.damaged, self.counts_damage = closest, 0, True
        self.stopping = False

    async def frames(self, bitrate: int) -> AsyncIterator[tuple[bytes, bool]]:
        self.stopping = False
        FakeStream.bitrates.append((self.settings.id, bitrate))
        errors = FakeStream.errors.get(self.settings.id, [])
        if errors:
            raise CameraError(errors.pop(0))
        while not self.stopping:
            yield b"\0\0\1\x65", True
            await asyncio.sleep(0.001)

    def stop(self) -> None:
        self.stopping = True


@pytest.fixture(autouse=True)
def fakes(monkeypatch: pytest.MonkeyPatch) -> None:
    def track(name: str, _source: Any) -> Any:
        result = FakeTrack()
        result.name = name  # type: ignore[attr-defined]
        return result

    monkeypatch.setattr(media_module, "CameraStream", FakeStream)
    monkeypatch.setattr(media_module.rtc, "Room", FakeRoom)
    monkeypatch.setattr(media_module.rtc, "EncodedVideoSource", FakeSource)
    monkeypatch.setattr(media_module.rtc.LocalVideoTrack, "create_video_track", track)
    monkeypatch.setattr(FakeStream, "errors", {})
    monkeypatch.setattr(FakeStream, "bitrates", [])
    monkeypatch.setattr(FakeTrack, "delivers", True)
    monkeypatch.setattr(FakeTrack, "stuck", False)


@contextlib.asynccontextmanager
async def running(media: Media) -> AsyncIterator[FakeRoom]:
    task = asyncio.create_task(media.run("wss://video", "secret-token"))
    await asyncio.sleep(0.05)
    try:
        yield FakeRoom.last
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def states(media: Media) -> dict[str, str]:
    return {entry["id"]: entry["state"] for entry in media.report()}


def test_track_names_match_what_the_website_expects() -> None:
    async def scenario() -> None:
        media = Media([camera(), camera("rear"), camera("spare", device="off")])
        async with running(media) as room:
            assert sorted(room.tracks.values()) == ["camera", "camera.rear"]
            assert states(media) == {"front": "live", "rear": "live"}
            assert media.connected and media.frames > 0
        assert room.log[-1] == "disconnected"
        assert not media.connected and states(media) == {"front": "off", "rear": "off"}

    asyncio.run(scenario())


def test_only_the_chosen_camera_is_sent() -> None:
    async def scenario() -> None:
        media = Media([camera(), camera("rear")])
        async with running(media) as room:
            media.set_policy(None, "rear", only_active=True)
            await asyncio.sleep(0.05)
            assert states(media) == {"front": "off", "rear": "live"}
            media.set_policy(None, "gone", only_active=True)  # then the main camera
            await asyncio.sleep(0.05)
            assert states(media) == {"front": "live", "rear": "off"}
            media.set_policy(None, None)
            await asyncio.sleep(0.05)
            assert states(media) == {"front": "live", "rear": "live"}
            assert sorted(room.tracks.values()) == ["camera", "camera.rear"]

    asyncio.run(scenario())


def test_the_video_rests_while_nobody_is_watching(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(media_module, "REST_AFTER_SECONDS", 0.2)

    async def scenario() -> None:
        FakeStream.errors["rear"] = ["Camera was unplugged."]
        media = Media([camera(), camera("rear")])
        async with running(media) as room:
            assert states(media)["front"] == "live"  # a moment, so that the owner can test it
            room.join("robot-media:1234:obs")
            await asyncio.sleep(1.2)
            front, rear = media.report()
            assert (front["state"], front["paused"]) == ("off", True)
            assert rear["state"] == "error" and "paused" not in rear
            assert room.tracks == {}

            room.join("user-anna:1")
            await asyncio.sleep(0.05)
            assert "paused" not in media.report()[0] and states(media)["front"] == "live"
            await asyncio.sleep(1.2)
            assert states(media)["front"] == "live"

            room.is_recording = True
            room.leave("user-anna:1")
            await asyncio.sleep(1.2)
            assert states(media)["front"] == "live"
            room.is_recording = False
            media.set_policy(None, "rear", only_active=True)
            media.set_policy(None, None)
            await asyncio.sleep(1.5)
            assert states(media)["front"] == "off"

            media.set_policy(None, None, efficiency_mode=False)
            await asyncio.sleep(1.5)
            assert states(media)["front"] == "live"

    asyncio.run(scenario())


def test_the_microphone_rests_too(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(media_module, "REST_AFTER_SECONDS", 0.2)
    running_now = []

    async def sound(_device: str) -> AsyncIterator[bytes]:
        running_now.append(1)
        try:
            while True:
                yield b"\0" * media_module.FRAME_SAMPLES * 2
                await asyncio.sleep(0.001)
        finally:
            running_now.pop()

    class Sound(FakeSource):
        def __init__(self, *_arguments: Any, **_options: Any) -> None:
            pass

        async def capture_frame(self, _frame: Any) -> None:  # type: ignore[override]
            pass

    monkeypatch.setattr(media_module, "microphone_frames", sound)
    monkeypatch.setattr(media_module.rtc, "AudioSource", Sound)
    monkeypatch.setattr(
        media_module.rtc.LocalAudioTrack,
        "create_audio_track",
        lambda name, _source: SimpleNamespace(name=name),
    )

    async def scenario() -> None:
        async with running(Media([], "default")) as room:
            assert running_now and list(room.tracks.values()) == ["microphone"]
            await asyncio.sleep(1.2)
            assert not running_now and room.tracks == {}
            room.join("user-anna:1")
            await asyncio.sleep(0.05)
            assert running_now and list(room.tracks.values()) == ["microphone"]

    asyncio.run(scenario())


def test_a_picture_from_the_website_replaces_the_size_and_the_limit() -> None:
    async def scenario() -> None:
        media = Media([camera(), camera("rear")])
        async with running(media) as room:
            for _ in range(2):  # the server repeats itself
                media.set_policy(500, None, {"front": "SHARP", "rear": "UNKNOWN"})
                await asyncio.sleep(0.05)
            front, rear = media.report()
            assert (front["width"], front["height"], front["targetFps"]) == (1920, 1080, 30)
            assert (rear["width"], rear["height"], rear["targetFps"]) == (640, 480, 25)
            assert states(media) == {"front": "live", "rear": "live"}
            # The new size needs a new track, the other camera keeps its own.
            assert room.log.count("-camera") == 1 and "-camera.rear" not in room.log
            media.set_policy(None, None)
            await asyncio.sleep(0.05)
            assert media.report()[0]["width"] == 640
        rates = [rate for name, rate in FakeStream.bitrates if name == "front"]
        assert rates == [1200, 5000, 1200]

    asyncio.run(scenario())


def test_the_report_counts_pictures_and_damage(monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        media = Media([camera()])
        async with running(media):
            assert "fps" not in media.report()[0]  # too early to say
            monkeypatch.setattr(media_module, "MEASURE_SECONDS", 0.01)
            source = media._cameras[0]
            source._start_measuring()
            source.stream.damaged += 1_000_000
            await asyncio.sleep(0.05)
            report = media.report()[0]
            assert report["fps"] > 10 and report["damagedPercent"] == 100
            await asyncio.sleep(0.05)
            assert media.report()[0]["damagedPercent"] == 0  # only what is new
            source.stream.counts_damage = False
            await asyncio.sleep(0.05)
            assert "damagedPercent" not in media.report()[0]

    asyncio.run(scenario())


def test_new_bitrate_restarts_the_encoder_but_keeps_the_track() -> None:
    async def scenario() -> None:
        media = Media([camera()])
        async with running(media) as room:
            media.set_policy(500, None)
            await asyncio.sleep(0.05)
            media.set_policy(500, None)  # the server repeats itself
            media.set_policy(3000, None)  # never above the robot's own limit
            await asyncio.sleep(0.05)
            assert room.log == ["+camera"]
        assert [rate for _id, rate in FakeStream.bitrates] == [1200, 500, 1200]

    asyncio.run(scenario())


def test_an_unplugged_camera_does_not_disturb_the_others(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def scenario() -> None:
        FakeStream.errors["front"] = ["Camera was unplugged."] * 3
        media = Media([camera(), camera("rear")])
        async with running(media):
            assert states(media) == {"front": "error", "rear": "live"}
            assert media.report()[0]["error"] == "Camera was unplugged."
            for _ in range(3):
                media.restart()  # skips the wait
                await asyncio.sleep(0.05)
            assert states(media) == {"front": "live", "rear": "live"}
            assert "error" not in media.report()[0]

    with caplog.at_level(logging.INFO):
        asyncio.run(scenario())
    assert caplog.text.count("Camera was unplugged.") == 1
    assert "secret-token" not in caplog.text


def test_an_old_server_that_drops_the_video_is_named(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(FakeTrack, "delivers", False)
    monkeypatch.setattr(media_module, "DELIVERY_TIMEOUT_SECONDS", 0.1)

    async def scenario() -> None:
        media = Media([camera()])
        async with running(media) as room:
            assert states(media) == {"front": "starting"} and media.frames == 0
            await asyncio.sleep(0.7)
            assert media.report()[0]["error"] == OLD_SERVER
            assert not room.tracks

    asyncio.run(scenario())
    assert caplog.text.count(OLD_SERVER) == 1


def test_run_returns_when_the_connection_ends_and_waits_without_cameras() -> None:
    async def scenario() -> None:
        media = Media([camera()])
        task = asyncio.create_task(media.run("wss://video", "token"))
        await asyncio.sleep(0.02)
        FakeRoom.last.handlers["disconnected"](None)
        await asyncio.wait_for(task, 1)

        with pytest.raises(TimeoutError):
            await asyncio.wait_for(Media([]).run("wss://video", "token"), 0.05)

    asyncio.run(scenario())


def test_a_stuck_connection_is_given_up(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(media_module, "STUCK_TIMEOUT_SECONDS", 0.5)

    async def scenario() -> None:
        media = Media([camera()])
        task = asyncio.create_task(media.run("wss://video", "token"))
        await asyncio.sleep(2.2)
        assert states(media) == {"front": "live"} and not task.done()
        monkeypatch.setattr(FakeTrack, "stuck", True)
        await asyncio.wait_for(task, 4)

    asyncio.run(scenario())
    assert "The video connection was lost. Connecting again." in caplog.text
