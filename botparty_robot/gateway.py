"""Control connection to the BotParty server (WebSocket)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import time
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp

from .protocol import MAX_MESSAGE_BYTES, ControlCommand, parse_json
from .redaction import redact_text
from .ws_protocol import WS_EVENTS, WS_PROTOCOL_VERSION

logger = logging.getLogger("botparty.gateway")

CLAIM_TIMEOUT_SEC = 10.0
MAX_RETRY_SEC = 30.0
MAX_ANNOUNCED_PAUSE_SEC = 60.0
STABLE_AFTER_SEC = 10.0
CLOSED_TYPES = {
    aiohttp.WSMsgType.CLOSE,
    aiohttp.WSMsgType.CLOSING,
    aiohttp.WSMsgType.CLOSED,
    aiohttp.WSMsgType.ERROR,
}


class RobotLoginRejected(RuntimeError):
    """The server did not accept the robot login, usually because it has expired."""


class ReplacedByOtherRobot(RuntimeError):
    """Another client with the same token has taken over."""


def websocket_url(server_url: str) -> str:
    scheme, _, address = server_url.partition("://")
    return f"{'ws' if scheme == 'http' else 'wss'}://{address}/ws"


class GatewayConnection:
    """Keeps the control connection open and hands incoming messages to the client."""

    def __init__(
        self,
        url: str,
        *,
        session: Callable[[], aiohttp.ClientSession],
        auth_token: Callable[[], str],
        running: Callable[[], bool],
        on_command: Callable[[ControlCommand], None],
        on_emergency_stop: Callable[[], None],
        on_actions: Callable[[dict[str, Any]], None],
        on_connected: Callable[[str], Awaitable[None]],
        on_disconnected: Callable[[], Awaitable[None]],
        on_shutdown: Callable[[str, str, float], Awaitable[None]],
        refresh_login: Callable[[], Awaitable[float | None]],
    ) -> None:
        self._url = url
        self._session = session
        self._auth_token = auth_token
        self._running = running
        self._on_command = on_command
        self._on_emergency_stop = on_emergency_stop
        self._on_actions = on_actions
        self._on_connected = on_connected
        self._on_disconnected = on_disconnected
        self._on_shutdown = on_shutdown
        self._refresh_login = refresh_login
        self._ws: aiohttp.ClientWebSocketResponse[bool] | None = None
        self._connected = False
        self._retry_after_sec: float | None = None
        self._shutdown_reason: str | None = None
        self._just_signed_in = False
        self._was_stable = False

    @property
    def connected(self) -> bool:
        return self._connected

    async def send_event(self, event: str, data: dict[str, Any]) -> bool:
        """Send an event. Returns False if there is no connection."""

        ws = self._ws
        if not self._connected or ws is None:
            return False
        try:
            await ws.send_json({"event": event, "data": data})
        except (aiohttp.ClientError, OSError, RuntimeError):
            return False
        return True

    async def run(self) -> None:
        failures = 0
        while self._running():
            self._retry_after_sec = None
            delay: float | None = None
            try:
                await self._connect_and_listen()
            except RobotLoginRejected as exc:
                logger.info("The robot login is no longer valid (%s), signing in again", exc)
                # None means signed in again, otherwise the seconds to wait.
                delay = await self._refresh_login()
                if delay is None and not self._just_signed_in:
                    self._just_signed_in = True
                    delay = 0.0
            except ReplacedByOtherRobot:
                logger.warning("Another robot client is using this token. Waiting before retrying.")
                delay = MAX_RETRY_SEC
            except (aiohttp.ClientError, OSError, TimeoutError, RuntimeError) as exc:
                logger.warning("Control connection failed: %s", str(exc) or type(exc).__name__)
            if not self._running():
                return
            if self._was_stable:
                failures, self._was_stable = 0, False
            if delay is None:
                delay = self._retry_after_sec or min(2.0**failures, MAX_RETRY_SEC)
                delay += random.uniform(0, 0.5)
            failures += 1
            logger.info("Reconnecting in %.0f s", delay)
            await asyncio.sleep(delay)

    async def _connect_and_listen(self) -> None:
        async with self._session().ws_connect(
            self._url, heartbeat=10, max_msg_size=MAX_MESSAGE_BYTES
        ) as ws:
            await ws.send_json(
                {
                    "event": WS_EVENTS["ROBOT_CLAIM"],
                    "data": {
                        "robotAuthToken": self._auth_token(),
                        "protocolVersion": WS_PROTOCOL_VERSION,
                    },
                }
            )
            await asyncio.wait_for(self._wait_for_claim(ws), CLAIM_TIMEOUT_SEC)
            self._ws = ws
            self._connected = True
            self._just_signed_in = False
            connected_at = time.monotonic()
            # The setup wizard waits for this line.
            logger.info("The robot is online")
            try:
                reason, self._shutdown_reason = self._shutdown_reason, None
                await self._on_connected(reason or "reconnect")
                await self._listen(ws)
                logger.warning("Control connection closed (code %s)", ws.close_code)
            finally:
                self._was_stable = time.monotonic() - connected_at > STABLE_AFTER_SEC
                self._ws = None
                self._connected = False
                if self._running():
                    await self._on_disconnected()

    async def _listen(self, ws: aiohttp.ClientWebSocketResponse[bool]) -> None:
        while True:
            message = await ws.receive()
            if message.type == aiohttp.WSMsgType.TEXT:
                await self._handle_message(message.data)
            elif message.type in CLOSED_TYPES:
                if str(message.extra or "").startswith("Replaced"):
                    raise ReplacedByOtherRobot
                return

    async def _wait_for_claim(self, ws: aiohttp.ClientWebSocketResponse[bool]) -> None:
        async for message in ws:
            if message.type != aiohttp.WSMsgType.TEXT:
                continue
            event, data = _read_event(message.data)
            if event == WS_EVENTS["ROBOT_CLAIM"] and data.get("success") is True:
                return
            if event in (WS_EVENTS["ROBOT_CLAIM"], WS_EVENTS["ERROR"]):
                raise RobotLoginRejected(_message(data, "no reason given"))
            await self._handle_message(message.data)
        raise RuntimeError(f"the server closed the connection (code {ws.close_code})")

    async def _handle_message(self, raw: str) -> None:
        event, data = _read_event(raw)
        if event == WS_EVENTS["CONTROL_EMERGENCY_STOP"]:
            self._on_emergency_stop()
        elif event == WS_EVENTS["CONTROL_COMMAND"]:
            try:
                self._on_command(ControlCommand.model_validate(data))
            except Exception as exc:
                logger.warning("Ignored a command: %s", exc)
        elif event == WS_EVENTS["ROBOT_ACTIONS"]:
            self._on_actions(data)
        elif event == WS_EVENTS["ERROR"]:
            logger.warning("Message from the server: %s", _message(data, "unknown error"))
        elif event == WS_EVENTS["SERVER_SHUTDOWN"]:
            await self._server_restarts(data)

    async def _server_restarts(self, data: dict[str, Any]) -> None:
        retry_after = data.get("retryAfterMs")
        seconds = retry_after / 1000.0 if isinstance(retry_after, (int, float)) else 12.0
        self._retry_after_sec = min(max(1.0, seconds), MAX_ANNOUNCED_PAUSE_SEC)
        self._shutdown_reason = str(data.get("reason") or "restart")
        message = _message(data, "The server restarts.")
        logger.info("%s", message)
        with contextlib.suppress(Exception):
            await self._on_shutdown(self._shutdown_reason, message, self._retry_after_sec)


def _read_event(raw: str) -> tuple[str, dict[str, Any]]:
    try:
        payload = parse_json(raw)
    except (ValueError, RecursionError):
        return "", {}
    if not isinstance(payload, dict):
        return "", {}
    data = payload.get("data")
    return str(payload.get("event") or ""), data if isinstance(data, dict) else {}


def _message(data: dict[str, Any], default: str) -> str:
    return redact_text(str(data.get("message") or default))[:240]
