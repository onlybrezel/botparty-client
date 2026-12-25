"""Regular reports to the BotParty server: heartbeat, telemetry, dashboard actions and logs."""

from __future__ import annotations

import asyncio
import platform
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import aiohttp

from . import __version__
from .client_state import logger
from .protocol import parse_json
from .redaction import redact_text
from .ws_protocol import WS_EVENTS

if TYPE_CHECKING:
    from .client import BotPartyClient

REPORT_INTERVAL_SEC = 10
TELEMETRY_INTERVAL_SEC = 30
LOG_INTERVAL_SEC = 2


class ServerApi:
    """Uses the control connection and falls back to HTTP while it is down."""

    def __init__(self, client: BotPartyClient) -> None:
        self._client = client
        self._telemetry_sent_at: float | None = None
        self._last_cpu: tuple[float, float] | None = None

    async def report_loop(self) -> None:
        while True:
            await self.report()
            await asyncio.sleep(REPORT_INTERVAL_SEC)

    async def log_loop(self) -> None:
        while True:
            await self._client.log_stream.upload(self._post_logs)
            await asyncio.sleep(LOG_INTERVAL_SEC)

    async def report(self) -> None:
        gateway = self._client._gateway
        try:
            if gateway.connected:
                await gateway.send_event(WS_EVENTS["ROBOT_HEARTBEAT"], {})
                await gateway.send_event(WS_EVENTS["ROBOT_ACTIONS_PULL"], {})
            else:
                await self.post("robots/heartbeat", {})
                payload = await self.post("robots/actions/poll", {})
                if isinstance(payload, dict):
                    self._client.on_actions(payload)
        except (aiohttp.ClientError, OSError, TimeoutError, ValueError) as exc:
            logger.debug("Report failed: %s", exc)
        now = time.monotonic()
        if self._telemetry_sent_at is None or now - self._telemetry_sent_at >= (
            TELEMETRY_INTERVAL_SEC
        ):
            await self.send_telemetry()

    async def send_telemetry(self) -> None:
        if self._client.stopping:
            return  # the motors are locked now, but nobody pressed the emergency stop
        self._telemetry_sent_at = time.monotonic()
        payload = self.telemetry()
        try:
            if not await self._client._gateway.send_event(WS_EVENTS["ROBOT_TELEMETRY"], payload):
                await self.post("robots/telemetry", payload)
        except (aiohttp.ClientError, OSError, TimeoutError, ValueError) as exc:
            logger.debug("Telemetry failed: %s", exc)

    async def post(self, path: str, body: dict[str, Any]) -> Any:
        """Send JSON as this robot. Returns the answer, or None if it was refused."""

        token = self._client.robot_auth_token
        if not token:
            return None
        async with self._client._get_session().post(
            f"{self._client.config.server.url}/api/v1/{path}",
            json=body,
            headers={"Authorization": f"Bearer {token}"},
            timeout=aiohttp.ClientTimeout(total=5),
            allow_redirects=False,
        ) as response:
            status, raw = response.status, await response.read()
        if status == 401 and await self._client.renew_login(token):
            return await self.post(path, body)
        if status not in (200, 201, 204):
            return None
        return parse_json(raw) if raw else {}

    async def _post_logs(self, body: dict[str, Any]) -> bool:
        try:
            return await self.post("robots/logs", body) is not None
        except (aiohttp.ClientError, OSError, TimeoutError, ValueError):
            return False

    def telemetry(self) -> dict[str, Any]:
        client = self._client
        values = {
            "clientVersion": __version__,
            "pythonVersion": platform.python_version(),
            "cpuPercent": _measure(self._cpu_percent),
            "memoryPercent": _measure(_memory_percent),
            "temperatureC": _measure(_temperature_c),
            "uptimeSec": _measure(_uptime_sec),
            "controlConnected": client._gateway.connected,
            "livekitConnected": client.media.connected,
            "commandsReceived": client.control.commands_received,
            "cameraFrames": client.media.frames,
            "cameras": client.media.report(),
            "emergencyStopped": client.control.safety.emergency,
            "motorProblem": redact_text(client.control.problem)[:200] or None,
        }
        return {key: value for key, value in values.items() if value is not None}

    def _cpu_percent(self) -> float | None:
        """Average load since the previous call."""

        with open("/proc/stat", encoding="utf-8") as handle:
            fields = [float(value) for value in handle.readline().split()[1:]]
        idle, total = fields[3], sum(fields)
        previous, self._last_cpu = self._last_cpu, (idle, total)
        if previous is None or total <= previous[1]:
            return None
        return 100.0 * (1.0 - (idle - previous[0]) / (total - previous[1]))


def _measure(read: Callable[[], float | None]) -> float | None:
    try:
        value = read()
    except (OSError, ValueError, IndexError, KeyError):
        return None
    return None if value is None else round(value, 1)


def _memory_percent() -> float:
    memory: dict[str, float] = {}
    with open("/proc/meminfo", encoding="utf-8") as handle:
        for line in handle:
            name, value = line.split(":", 1)
            memory[name] = float(value.split()[0])
    return 100.0 * (1.0 - memory["MemAvailable"] / memory["MemTotal"])


def _temperature_c() -> float:
    with open("/sys/class/thermal/thermal_zone0/temp", encoding="utf-8") as handle:
        return float(handle.read()) / 1000.0


def _uptime_sec() -> float:
    with open("/proc/uptime", encoding="utf-8") as handle:
        return int(float(handle.read().split()[0]))
