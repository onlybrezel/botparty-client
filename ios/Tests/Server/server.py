"""A small BotParty for the simulator: the robot API, a viewer and the hardware of the phone.

The app only sees what the real server sends. The tests press the buttons of the website under /test
and read there what has arrived. Pictures go through a real LiveKit server.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import struct
import time
import uuid
import zlib
from pathlib import Path
from typing import Any

import numpy as np
from aiohttp import web
from livekit import rtc

ROBOT_ID = "0b8f7a56-6f0c-4c0e-9d53-6f6c40b1a111"
LIVEKIT = "ws://127.0.0.1:7880"
# What `livekit-server --dev` accepts.
DEV_KEY, DEV_SECRET = "devkey", "secret"
OUTPUT = Path(__file__).parent.parent.parent / "build" / "viewer"


def livekit_token(identity: str, name: str, **video: Any) -> str:
    def part(data: bytes) -> bytes:
        return base64.urlsafe_b64encode(data).rstrip(b"=")

    claims = {
        "iss": DEV_KEY,
        "sub": identity,
        "name": name,
        "nbf": int(time.time()) - 60,
        "exp": int(time.time()) + 3600,
        "video": {"room": "robot", "roomJoin": True, **video},
    }
    head = part(b'{"alg":"HS256","typ":"JWT"}') + b"." + part(json.dumps(claims).encode())
    signature = hmac.new(DEV_SECRET.encode(), head, hashlib.sha256).digest()
    return (head + b"." + part(signature)).decode()


class Viewer:
    """Watches like somebody on the website and measures how old the pictures are."""

    def __init__(self) -> None:
        self.room: rtc.Room | None = None
        self.tasks: list[asyncio.Task[None]] = []
        self.stats: dict[str, Any] = {"frames": 0}
        self.picture: np.ndarray | None = None
        self.seen: list[tuple[float, float | None]] = []

    async def start(self) -> None:
        await self.stop()
        self.stats, self.seen = {"frames": 0, "sound": False}, []
        self.room = rtc.Room()

        @self.room.on("track_subscribed")
        def subscribed(track: rtc.Track, *_: Any) -> None:
            if track.kind == rtc.TrackKind.KIND_VIDEO:
                self.forget()  # the stream of an earlier track would count its pictures again
                self.tasks.append(asyncio.create_task(self.watch(track)))
            else:
                self.stats["sound"] = True

        await self.room.connect(
            LIVEKIT, livekit_token("user-1:tab", "anna", canPublish=False, canSubscribe=True)
        )

    async def watch(self, track: rtc.Track) -> None:
        async for event in rtc.VideoStream(track, format=rtc.VideoBufferType.RGB24):
            frame = event.frame
            pixels = np.frombuffer(frame.data, np.uint8).reshape(frame.height, frame.width, 3)
            self.picture = np.rot90(pixels, -int(event.rotation))
            self.seen.append((time.monotonic(), self.age(self.picture)))
            self.seen = [entry for entry in self.seen if entry[0] > time.monotonic() - 5]
            self.stats["frames"] += 1

    @staticmethod
    def age(picture: np.ndarray) -> float | None:
        """Seconds between drawing and seeing, from the black and white fields at the top."""

        height, width, _ = picture.shape
        row = picture[int(height * 0.02)].mean(axis=1)
        fields = [row[int((bit + 0.5) * width / 28)] for bit in range(28)]
        if any(60 < field < 190 for field in fields):
            return None
        drawn = int("".join("1" if field > 128 else "0" for field in fields), 2) / 1000
        now = time.localtime()
        today = now.tm_hour * 3600 + now.tm_min * 60 + now.tm_sec + time.time() % 1
        return today - drawn

    def report(self) -> dict[str, Any]:
        recent = [entry for entry in self.seen if entry[0] > time.monotonic() - 3]
        ages = sorted(age for _, age in recent if age is not None)
        report = {**self.stats, "fps": round(len(recent) / 3, 1), "readable": len(ages)}
        if ages:
            report["delay"] = round(ages[len(ages) // 2], 3)
        if self.picture is not None and recent:
            report["height"], report["width"], _ = self.picture.shape
        return report

    def save(self, name: str) -> None:
        if self.picture is None:
            return
        OUTPUT.mkdir(parents=True, exist_ok=True)
        (OUTPUT / f"{name}.png").write_bytes(png(self.picture))
        (OUTPUT / f"{name}.json").write_text(json.dumps(self.report()))

    def forget(self) -> None:
        for task in self.tasks:
            task.cancel()
        self.tasks.clear()

    async def stop(self) -> None:
        self.forget()
        if self.room:
            await self.room.disconnect()
        self.room = None


def png(picture: np.ndarray) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    height, width, _ = picture.shape
    rows = b"".join(b"\0" + row.tobytes() for row in np.ascontiguousarray(picture))
    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", head)
        + chunk(b"IDAT", zlib.compress(rows, 3))
        + chunk(b"IEND", b"")
    )


class Website:
    def __init__(self) -> None:
        self.viewer = Viewer()
        self.socket: web.WebSocketResponse | None = None
        self.reset()

    def reset(self) -> None:
        self.code = "0123abcd-simulated-code"
        self.login = ""
        self.claims = 0
        self.connections = 0
        self.telemetry: dict[str, Any] = {}
        self.answers: dict[str, dict[str, Any]] = {}
        self.lines: list[str] = []
        self.logs: list[str] = []
        self.stream: dict[str, Any] = {"targetBitrateKbps": None, "efficiencyMode": True}
        self.phone: dict[str, Any] = {}

    # What the robot uses

    async def claim(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.claims += 1
        if body.get("claimToken") != self.code or len(body.get("deviceKey", "")) < 32:
            return web.json_response({"message": "Invalid claim token"}, status=401)
        self.login = f"robot-login-{uuid.uuid4()}"
        answer = {
            "robotId": ROBOT_ID,
            "token": livekit_token(f"robot-{ROBOT_ID}", "Rover", canPublish=True),
            "robotAuthToken": self.login,
            "livekitUrl": LIVEKIT,
            "ingress": None,
            "stream": self.stream,
        }
        return web.json_response(answer, status=201)

    async def http(self, request: web.Request) -> web.Response:
        if request.headers.get("Authorization") != f"Bearer {self.login}":
            return web.json_response({"message": "Invalid robot authorization"}, status=401)
        self.take(request.match_info["path"], await request.json())
        return web.json_response({"ok": True, "actions": []}, status=201)

    async def control(self, request: web.Request) -> web.WebSocketResponse:
        socket = web.WebSocketResponse(heartbeat=10)
        await socket.prepare(request)
        async for message in socket:
            event = json.loads(message.data)
            data = event.get("data") or {}
            if event["event"] != "robot:claim":
                self.take(event["event"], data)
            elif data.get("robotAuthToken") == self.login:
                self.socket = socket
                self.connections += 1
                answer = {"success": True, "protocolVersion": 1}
                await socket.send_json({"event": "robot:claim", "data": answer})
            else:
                reason = "Invalid robot authorization"
                await socket.send_json({"event": "error", "data": {"message": reason}})
                await socket.close(code=1008, message=reason.encode())
        if self.socket is socket:
            self.socket = None
        return socket

    def take(self, event: str, data: dict[str, Any]) -> None:
        if event in ("robot:telemetry", "telemetry"):
            self.telemetry = data
        elif event == "control:ack":
            self.answers[data["commandId"]] = data
        elif event == "logs":
            self.logs += data["lines"]

    async def hardware(self, request: web.Request) -> web.Response:
        """The simulated phone tells what its boards have received and asks what happens to it."""

        self.lines += (await request.json())["lines"]
        return web.json_response(
            {
                "heat": "fine",
                "call": False,
                "camera": "fine",
                "code": None,
                "bluetooth": "on",
                "board": "near",
                **self.phone,
            }
        )

    # What the tests use

    async def send(self, event: str, data: dict[str, Any]) -> None:
        if self.socket is not None:
            await self.socket.send_json({"event": event, "data": data})

    async def test(self, request: web.Request) -> web.Response:
        body = await request.json() if request.can_read_body else {}
        match request.match_info["name"]:
            case "reset":
                await self.viewer.stop()
                self.reset()
            case "press":
                return web.json_response(await self.press(body["command"], body.get("value")))
            case "emergency":
                await self.send("control:emergency-stop", {"robotId": ROBOT_ID})
            case "action":
                action = {"id": str(uuid.uuid4()), "type": body["type"], "durationSec": 300}
                await self.actions([action])
            case "stream":
                self.stream.update(body)
                await self.actions([])
            case "phone":
                self.phone = body
            case "viewer":
                await (self.viewer.start() if body["on"] else self.viewer.stop())
            case "save":
                self.viewer.save(body["name"])
            case "disconnect":
                await self.hang_up()
            case "forget-lines":
                self.lines.clear()
            case "withdraw":
                self.code = self.login = "withdrawn"
                await self.hang_up()
        return web.json_response(self.state())

    def state(self) -> dict[str, Any]:
        return {
            "online": self.socket is not None,
            "claims": self.claims,
            "connections": self.connections,
            "telemetry": self.telemetry,
            "lines": self.lines,
            "logs": self.logs,
            "viewer": self.viewer.report(),
        }

    async def hang_up(self) -> None:
        socket, self.socket = self.socket, None
        if socket is not None:
            await socket.close()

    async def actions(self, actions: list[dict[str, Any]]) -> None:
        data = {"robotId": ROBOT_ID, "stream": self.stream, "actions": actions}
        await self.send("robot:actions", data)

    async def press(self, command: str, value: Any) -> dict[str, Any]:
        number = str(uuid.uuid4())
        started = time.monotonic()
        await self.send(
            "control:command",
            {
                "commandId": number,
                "command": command,
                "value": value,
                "timestamp": int(time.time() * 1000),
                "metadata": {"robotId": ROBOT_ID, "source": "browser"},
            },
        )
        while number not in self.answers and time.monotonic() < started + 5:
            await asyncio.sleep(0.002)
        took = round((time.monotonic() - started) * 1000, 1)
        return {**self.answers.get(number, {"status": "none"}), "milliseconds": took}


def main() -> None:
    website = Website()
    app = web.Application()
    app.router.add_post("/api/v1/robots/claim", website.claim)
    app.router.add_post("/api/v1/robots/{path:.+}", website.http)
    app.router.add_get("/ws", website.control)
    app.router.add_post("/simulation/phone", website.hardware)
    app.router.add_post("/test/{name}", website.test)
    with contextlib.suppress(KeyboardInterrupt):
        web.run_app(app, host="127.0.0.1", port=8088, print=None, access_log=None)


if __name__ == "__main__":
    main()
