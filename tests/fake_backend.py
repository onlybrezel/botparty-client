"""A small BotParty server that sends the payloads of the real one."""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace
from typing import Any

from aiohttp import web
from fakes import until

ROBOT_ID = "0b8f7a56-6f0c-4c0e-9d53-6f6c40b1a111"


def command_message(command: str, value: Any = None, **extra: Any) -> dict[str, Any]:
    """control:command as sent by the gateway's control handler."""

    return {
        "event": "control:command",
        "data": {
            "commandId": str(uuid.uuid4()),
            "command": command,
            "value": value,
            # The server clock may differ from the robot's clock.
            "timestamp": 1_000,
            "metadata": {
                "user": {
                    "id": "6a4c9a5e-0a3f-4c25-a6d5-57a3f5c4f222",
                    "username": "anna",
                    "role": "USER",
                    "isGuest": False,
                    "isRobotOwner": False,
                    "isSiteAdmin": False,
                    "isSiteModerator": False,
                },
                "robotId": ROBOT_ID,
                "source": "browser",
            },
            **extra,
        },
    }


def actions_message(*types: str, stream: Any = None, **extra: Any) -> dict[str, Any]:
    return {
        "event": "robot:actions",
        "data": {
            "robotId": ROBOT_ID,
            "stream": stream,
            "actions": [
                {
                    "id": str(uuid.uuid4()),
                    "type": action,
                    "createdAt": "2027-01-05T10:00:00.000Z",
                    "alreadyQueued": False,
                    **extra,
                }
                for action in types
            ],
        },
    }


class FakeBackend:
    def __init__(self) -> None:
        self.url = ""
        self.claim_status = 201
        self.claims: list[dict[str, Any]] = []
        self.valid_login = ""
        self.received: list[dict[str, Any]] = []
        self.connections = 0
        self.ws: web.WebSocketResponse | None = None
        self.http: list[tuple[str, dict[str, Any]]] = []
        self.queued_actions = actions_message()["data"]

    async def __aenter__(self) -> FakeBackend:
        app = web.Application()
        app.router.add_post("/api/v1/robots/claim", self._claim)
        app.router.add_post("/api/v1/robots/{path:.+}", self._http)
        app.router.add_get("/ws", self._websocket)
        self._runner = web.AppRunner(app, shutdown_timeout=0.1)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self.url = f"http://127.0.0.1:{self._runner.addresses[0][1]}"
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self._runner.cleanup()

    async def _claim(self, request: web.Request) -> web.Response:
        self.claims.append(await request.json())
        if self.claim_status != 201:
            return web.json_response({"message": "Invalid claim token"}, status=self.claim_status)
        self.valid_login = f"robot-login-{len(self.claims)}"
        return web.json_response(
            {
                "robotId": ROBOT_ID,
                "token": "livekit-token",
                "robotAuthToken": self.valid_login,
                "publishTokens": {},
                "livekitUrl": "ws://127.0.0.1:7880",
                "ingress": None,
                "stream": {"targetBitrateKbps": None, "activeCameraId": None, "cameras": []},
            },
            status=201,
        )

    async def _http(self, request: web.Request) -> web.Response:
        assert request.headers["Authorization"].startswith("Bearer ")
        path = request.match_info["path"]
        self.http.append((path, await request.json()))
        return web.json_response(
            self.queued_actions if path == "actions/poll" else {"ok": True}, status=201
        )

    async def _websocket(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        claim = await ws.receive_json()
        assert claim["event"] == "robot:claim"
        if claim["data"]["robotAuthToken"] != self.valid_login:
            await ws.send_json(
                {"event": "error", "data": {"message": "Invalid robot authorization"}}
            )
            await ws.close(code=1008, message=b"Invalid robot authorization")
            return ws
        await ws.send_json(
            {
                "event": "robot:claim",
                "data": {
                    "success": True,
                    "robotId": ROBOT_ID,
                    "protocolVersion": 1,
                    "minProtocolVersion": 1,
                    "clientProtocolVersion": claim["data"]["protocolVersion"],
                },
            }
        )
        self.connections += 1
        self.ws = ws
        async for message in ws:
            self.received.append(message.json())
        return ws

    # --- What a test does as the server ------------------------------------------------

    async def send(self, message: dict[str, Any]) -> None:
        assert self.ws is not None
        await self.ws.send_json(message)

    async def command(self, command: str, value: Any = None) -> dict[str, Any]:
        """Send a command and return the robot's answer."""

        message = command_message(command, value)
        await self.send(message)
        return await self.answer(message["data"]["commandId"])

    async def answer(self, command_id: str) -> dict[str, Any]:
        def answers() -> list[dict[str, Any]]:
            return [
                item["data"]
                for item in self.received
                if item["event"] == "control:ack" and item["data"]["commandId"] == command_id
            ]

        await until(answers)
        assert len(answers()) == 1
        return answers()[0]

    def telemetry(self) -> dict[str, Any]:
        reports = [item["data"] for item in self.received if item["event"] == "robot:telemetry"]
        return reports[-1] if reports else {}


class FakeRoom:
    """Stands in for the LiveKit room."""

    def __init__(self) -> None:
        self.on_disconnected: Any = None
        self.local_participant = SimpleNamespace()

    def on(self, _event: str) -> Any:
        def register(callback: Any) -> Any:
            self.on_disconnected = callback
            return callback

        return register

    async def connect(self, _url: str, _token: str) -> None:
        await asyncio.sleep(0)

    async def disconnect(self) -> None:
        self.on_disconnected()


class FakeMedia:
    """Stands in for client_media: a robot without a camera."""

    def __init__(self, _host: Any) -> None:
        self.events: list[str] = []

    def _build_initial_camera_runtime_state(self) -> tuple[list[Any], str]:
        return [], "front"

    def _validate_media_mode(self) -> None:
        pass

    def _parse_target_bitrate_kbps(self, value: Any) -> Any:
        return value

    def _effective_target_bitrate_kbps(self) -> int:
        return 1200

    def _uses_direct_livekit_publisher(self) -> bool:
        return False

    def _total_camera_frames(self) -> int:
        return 0

    async def _start_all_cameras(self) -> None:
        self.events.append("start")

    async def _stop_media_tasks(self) -> None:
        self.events.append("stop")

    async def _restart_camera_pipeline(self, _reason: str, _camera: str | None = None) -> None:
        self.events.append("restart")

    async def _handle_gateway_reconnected(self, reason: str, _scope: str) -> None:
        self.events.append(f"reconnected {reason}")

    async def _handle_gateway_disconnected(self, _scope: str) -> None:
        self.events.append("disconnected")

    async def _handle_gateway_shutdown(
        self, reason: str, _message: str, retry_after_sec: float, _scope: str
    ) -> None:
        self.events.append(f"shutdown {reason} {retry_after_sec}")
