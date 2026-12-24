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


def camera(name: str = "front", **changes: Any) -> Any:
    values = {"id": name, "label": name.title(), "device": "test", "width": 640, "height": 480}
    values |= {"fps": 25, "bitrate": 1200, "on_demand": False, "fourcc": None, "encoder": "auto"}
    return SimpleNamespace(**(values | changes))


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
        self.token = ""

    def on(self, event: str) -> Any:
        return lambda handler: self.handlers.setdefault(event, handler)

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

    def __init__(self, settings: Any, _taken: Any) -> None:
        self.settings, self.device = settings, settings.device
        self.encoder, self.size = "libx264", "640x480"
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
    return {entry["id"]: entry["state"] for entry in media.status()}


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


def test_on_demand_camera_only_runs_while_selected() -> None:
    async def scenario() -> None:
        media = Media([camera(), camera("arm", on_demand=True)])
        async with running(media) as room:
            assert states(media) == {"front": "live", "arm": "off"}
            media.set_policy(None, "arm")
            await asyncio.sleep(0.05)
            assert states(media)["arm"] == "live"
            media.set_policy(None, "front")
            await asyncio.sleep(0.05)
            assert states(media)["arm"] == "off"
            assert room.log == ["+camera", "+camera.arm", "-camera.arm"]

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
            assert media.status()[0]["error"] == "Camera was unplugged."
            for _ in range(3):
                media.restart()  # skips the wait
                await asyncio.sleep(0.05)
            assert states(media) == {"front": "live", "rear": "live"}
            assert media.status()[0]["error"] is None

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
            assert media.status()[0]["error"] == OLD_SERVER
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
