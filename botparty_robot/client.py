"""The robot client: signs in, publishes video and keeps everything running."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections import deque
from collections.abc import Callable, Coroutine
from typing import Any, cast

import aiohttp
from livekit import rtc
from pydantic import ValidationError

from . import __version__, settings
from .auth import AuthFailure, ClientAuthenticator
from .client_media import ClientMediaComponent, MediaHost
from .client_state import (
    CameraRuntime,
    WatchdogStats,
    logger,
    run_in_background,
    should_emit_runtime_log,
)
from .config import RobotConfig
from .control import RobotControl
from .diagnostics import LogStream
from .gateway import GatewayConnection, websocket_url
from .health import serve_health
from .protocol import RemoteAction, RemoteActionsPayload, StreamPolicy
from .server_api import ServerApi
from .systemd import notify_systemd

MIN_RETRY_SEC = 5.0
MAX_RETRY_SEC = 30.0
TOKEN_REJECTED_RETRY_SEC = 60.0
CAMERA_STALLED_AFTER_SEC = 15.0
MAX_CAMERA_RESTART_WAIT_SEC = 60.0
DEFAULT_LOG_STREAM_SEC = 120.0


class BotPartyClient:
    def __init__(self, config: RobotConfig) -> None:
        self.config = config
        self.stats = WatchdogStats()
        self.robot_auth_token = ""
        self.log_stream = LogStream((settings.claim_token(config),))
        self._running = False
        self._stopping = asyncio.Event()
        self._loops: list[asyncio.Task[None]] = []
        self._gateway_started = False
        self._http_session: aiohttp.ClientSession | None = None
        self._robot_id: str | None = None
        self._last_claim_problem: str | None = None
        self._claim_retry_sec = 0.0
        self._seen_action_ids: deque[str] = deque(maxlen=256)
        self._action_lock = asyncio.Lock()

        # Shared with client_media.
        self._room: rtc.Room | None = None
        self._livekit_url = ""
        self._livekit_connected = False
        self._livekit_publish_token: str | None = None
        self._livekit_publish_tokens: dict[str, str] = {}
        self._remote_target_bitrate_kbps: int | None = None
        self._planned_reconnect_at = 0.0
        self._planned_reconnect_reason: str | None = None
        self._planned_disconnect_notice_sent = False
        self._shutdown_disconnect_task: asyncio.Task[None] | None = None
        self._recovery_restart_task: asyncio.Task[None] | None = None
        self._livekit_reconnect_task: asyncio.Task[None] | None = None
        self._room_shutdown_task: asyncio.Task[None] | None = None
        self._gateway_outage_started_at = 0.0
        self._gateway_outage_scope: str | None = None
        self._livekit_disconnected_during_gateway_outage = False
        self._camera_restart_lock = asyncio.Lock()
        self._active_room_session_id = 0
        self._active_room_disconnected_event: asyncio.Event | None = None
        self._room_reconnect_in_progress = False
        self.media = ClientMediaComponent(cast(MediaHost, self))
        self._configured_target_bitrate_kbps = self.media._parse_target_bitrate_kbps(
            settings.camera_bitrate_kbps(config)
        )
        (
            self._camera_runtimes,
            self._primary_camera_id,
        ) = self.media._build_initial_camera_runtime_state()
        self.media._validate_media_mode()

        self.api = ServerApi(self)
        self._authenticator = ClientAuthenticator(config, self._get_session)
        self.control = RobotControl(
            config,
            send_event=lambda event, data: self._gateway.send_event(event, data),
            on_emergency_change=self._send_telemetry_soon,
        )
        self._gateway = GatewayConnection(
            websocket_url(settings.server_url(config)),
            session=self._get_session,
            auth_token=lambda: self.robot_auth_token,
            running=lambda: self._running,
            on_command=self.control.on_command,
            on_emergency_stop=self.control.on_emergency_stop,
            on_actions=self.on_actions,
            on_connected=self._on_control_connected,
            on_disconnected=self._on_control_disconnected,
            on_shutdown=self._on_server_restart,
            refresh_login=self._refresh_login,
        )
        logging.getLogger("botparty").addHandler(self.log_stream)

    # --- Start and stop ----------------------------------------------------------------

    async def run(self) -> None:
        self._running = True
        notify_systemd("READY=1\nSTATUS=Connecting")
        await self.control.stop()
        self._start_loop("Watchdog", self._watchdog_loop)
        self._start_loop("Commands", self.control.command_loop)
        self._start_loop("Speech", self.control.speech_loop)
        self._start_loop("Supervisor", self._supervisor_loop)
        self._start_loop("Status page", lambda: serve_health(self._build_health_snapshot))
        self._start_loop("Reports", self.api.report_loop)
        self._start_loop("Logs", self.api.log_loop)

        media_retry = 2.0
        while self._running:
            if not await self._claim():
                await self._pause(self._claim_retry_sec)
                continue
            if not self._gateway_started:
                self._gateway_started = True
                self._start_loop("Control connection", self._gateway.run)
            started = time.monotonic()
            await self._publish_media()
            stable = time.monotonic() - started > MAX_RETRY_SEC
            media_retry = 2.0 if stable else min(media_retry * 2, MAX_RETRY_SEC)
            planned = self._planned_reconnect_at - time.time()
            self._planned_reconnect_at, self._planned_reconnect_reason = 0.0, None
            await self._pause(max(media_retry, planned))

    async def shutdown(self) -> None:
        logger.info("Shutting down")
        notify_systemd("STOPPING=1")
        self._running = False
        self._livekit_connected = False
        self._stopping.set()
        await self.control.stop(emergency=True)

        await self.media._stop_media_tasks()
        for task in (
            *self._loops,
            self._shutdown_disconnect_task,
            self._recovery_restart_task,
            self._livekit_reconnect_task,
            self._room_shutdown_task,
        ):
            if task is not None and not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        if self._room is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._room.disconnect(), timeout=3)
        await self.control.close()
        if self._http_session is not None:
            await self._http_session.close()
        logging.getLogger("botparty").removeHandler(self.log_stream)
        logger.info("Stopped")

    def _start_loop(self, name: str, work: Callable[[], Coroutine[Any, Any, None]]) -> None:
        """Run a loop until shutdown and start it again if it ever fails."""

        async def keep_running() -> None:
            while self._running:
                try:
                    await work()
                    return
                except Exception as exc:
                    logger.warning("%s failed, starting again: %r", name, exc)
                await self._pause(1.0)

        self._loops.append(asyncio.create_task(keep_running(), name=name))

    async def _pause(self, seconds: float) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stopping.wait(), max(0.0, seconds))

    def _get_session(self) -> aiohttp.ClientSession:
        if self._http_session is None or self._http_session.closed:
            self._http_session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=None, connect=10, sock_read=30)
            )
        return self._http_session

    # --- Signing in --------------------------------------------------------------------

    async def _claim(self) -> bool:
        """Sign in with the claim token. Also used when the robot login has expired."""

        result = await self._authenticator.claim(
            publish_camera_ids=(
                [runtime.camera_id for runtime in self._camera_runtimes]
                if self._uses_direct_livekit_publisher()
                else []
            )
        )
        if isinstance(result, AuthFailure):
            rejected = result.code == "token_rejected"
            if rejected:
                # Nothing of this robot may stay online with a withdrawn token.
                self._livekit_connected = False
                self._claim_retry_sec = TOKEN_REJECTED_RETRY_SEC
            else:
                self._claim_retry_sec = min(
                    max(self._claim_retry_sec * 2, MIN_RETRY_SEC), MAX_RETRY_SEC
                )
            if result.detail != self._last_claim_problem:
                self._last_claim_problem = result.detail
                logger.error("%s", result.detail)
                notify_systemd(f"STATUS={result.detail}")
            return False

        self._last_claim_problem = None
        self._claim_retry_sec = 0.0
        self._robot_id = result.robot_id
        self.robot_auth_token = result.robot_auth_token
        self._livekit_url = result.livekit_url
        self._livekit_publish_token = result.token
        self._livekit_publish_tokens = result.publish_tokens
        self._remote_target_bitrate_kbps = result.target_bitrate_kbps
        return True

    async def _refresh_login(self) -> float | None:
        return None if await self._claim() else self._claim_retry_sec

    # --- Control connection ------------------------------------------------------------

    async def _on_control_connected(self, reason: str) -> None:
        notify_systemd("STATUS=Connected")
        run_in_background(self.api.report(), "Report")
        self._send_telemetry_soon()
        try:
            await self.media._handle_gateway_reconnected(reason, "app")
        except Exception as exc:
            logger.warning("Video recovery failed: %s", exc)

    async def _on_control_disconnected(self) -> None:
        notify_systemd("STATUS=Connection lost, reconnecting")
        self.stats.reconnect_attempts += 1
        await self.control.stop()
        try:
            await self.media._handle_gateway_disconnected("app")
        except Exception as exc:
            logger.warning("Video handling failed: %s", exc)

    async def _on_server_restart(self, reason: str, message: str, retry_after_sec: float) -> None:
        await self.media._handle_gateway_shutdown(reason, message, retry_after_sec, "app")

    def _send_telemetry_soon(self) -> None:
        run_in_background(self.api.send_telemetry(), "Telemetry")

    # --- Actions from the dashboard ----------------------------------------------------

    def on_actions(self, data: dict[str, Any]) -> None:
        """Runs in the background so that a stop is never kept waiting."""

        try:
            payload = RemoteActionsPayload.model_validate(data)
        except ValidationError as exc:
            logger.warning("Ignored unreadable dashboard actions: %s", exc)
            return
        actions = []
        for item in payload.actions:
            try:
                action = RemoteAction.model_validate(item)
            except ValidationError:
                logger.warning("Ignored an unreadable dashboard action")
                continue
            # The same action can arrive by WebSocket and by HTTP.
            if action.id not in self._seen_action_ids:
                self._seen_action_ids.append(action.id)
                actions.append(action)
        if payload.stream is not None or actions:
            run_in_background(self._run_actions(payload.stream, actions), "Dashboard action")

    async def _run_actions(self, stream: StreamPolicy | None, actions: list[RemoteAction]) -> None:
        async with self._action_lock:
            for action in actions:
                logger.info("Dashboard action: %s", action.type)
                try:
                    await self._run_action(action)
                except Exception as exc:
                    logger.warning("Dashboard action %s failed: %s", action.type, exc)
            if stream is not None:
                await self._apply_stream_policy(stream)

    async def _run_action(self, action: RemoteAction) -> None:
        if action.type == "restart_video":
            await self._restart_camera_pipeline("restart from the dashboard")
        elif action.type == "restart_control":
            await self.control.restart_hardware()
        elif action.type == "restart_chat":
            await asyncio.to_thread(self.control.restart_speech)
        elif action.type == "reset_safety":
            await self.control.reset_emergency_stop()
        elif action.type == "set_log_stream":
            self.log_stream.enable(action.duration_sec or DEFAULT_LOG_STREAM_SEC)
        else:
            logger.info("This version does not know the action %s", action.type)

    async def _apply_stream_policy(self, stream: StreamPolicy) -> None:
        bitrate_before = self._effective_target_bitrate_kbps()
        camera_before = self._primary_camera_id
        self._remote_target_bitrate_kbps = stream.target_bitrate_kbps
        camera_id = (stream.active_camera_id or "").strip().lower()
        if camera_id != camera_before and any(
            runtime.camera_id == camera_id for runtime in self._camera_runtimes
        ):
            self._primary_camera_id = camera_id
            await self.media._sync_on_demand_cameras()
        if (
            self._effective_target_bitrate_kbps() != bitrate_before
            or self._primary_camera_id != camera_before
        ) and self._livekit_connected:
            await self._restart_camera_pipeline("new video settings")

    # --- Video -------------------------------------------------------------------------

    async def _publish_media(self) -> None:
        """Publish until LiveKit disconnects or the client stops."""

        if self._uses_direct_livekit_publisher():
            self._room = None
            self._livekit_connected = True
            try:
                await self._start_cameras_and_wait()
            finally:
                self._livekit_connected = False
                await self._stop_media_tasks()
        else:
            await self._publish_in_room()

    async def _publish_in_room(self) -> None:
        room = rtc.Room()
        self._active_room_session_id += 1
        session_id = self._active_room_session_id
        disconnected = asyncio.Event()

        @room.on("disconnected")
        def on_disconnected(*_args: object) -> None:
            disconnected.set()
            if session_id != self._active_room_session_id:
                return
            if self._gateway_outage_started_at > 0:
                self._livekit_disconnected_during_gateway_outage = True
            if self._running:
                if self._livekit_connected and self._planned_reconnect_at <= time.time():
                    logger.warning("Video connection lost")
                self._livekit_connected = False

        self._room = room
        self._active_room_disconnected_event = disconnected
        try:
            await room.connect(self._livekit_url, self._livekit_publish_token or "")
            self._livekit_connected = True
            self._planned_disconnect_notice_sent = False
            logger.info("Video connection ready")
            await self._start_cameras_and_wait()
        except Exception as exc:
            logger.error("Video connection failed: %s", exc)
        finally:
            self._livekit_connected = False
            await self._stop_media_tasks()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(room.disconnect(), timeout=5)
            self._room = None
            self._active_room_disconnected_event = None

    async def _start_cameras_and_wait(self) -> None:
        await self.media._start_all_cameras()
        while self._running and self._livekit_connected:
            await self._pause(0.5)

    async def _watchdog_loop(self) -> None:
        while True:
            notify_systemd("WATCHDOG=1")
            await asyncio.sleep(5)

    async def _supervisor_loop(self) -> None:
        while True:
            await asyncio.sleep(1)
            await self.control.retry_failed_stop()
            for runtime in self._camera_runtimes:
                await self._supervise_camera(runtime)

    async def _supervise_camera(self, runtime: CameraRuntime) -> None:
        now = time.monotonic()
        frames = runtime.manager.frame_count
        if frames > runtime.last_frame_count:
            runtime.last_frame_count = frames
            runtime.last_frame_at_monotonic = now
            runtime.state = "streaming"
            runtime.last_error = None
            if now - runtime.started_at_monotonic >= MAX_CAMERA_RESTART_WAIT_SEC:
                runtime.restart_count = 0

        task = runtime.task
        if (
            task is None
            or not self._livekit_connected
            or runtime.video_profile.capture_mode() == "none"
        ):
            return
        self._supervise_audio(runtime)
        if task.done():
            error = None if task.cancelled() else task.exception()
            problem = str(error) if error else "the camera stopped"
        elif now - (runtime.last_frame_at_monotonic or runtime.started_at_monotonic) > (
            CAMERA_STALLED_AFTER_SEC
        ):
            problem = "no new pictures"
        else:
            return

        if problem != runtime.last_error:
            runtime.last_error = problem
            logger.warning("Camera %s: %s. Trying again.", runtime.camera_id, problem)
        runtime.state = "restarting"
        wait = min(5.0 * runtime.restart_count, MAX_CAMERA_RESTART_WAIT_SEC)
        if now - runtime.started_at_monotonic >= wait:
            runtime.restart_count += 1
            self.stats.camera_task_restarts += 1
            await self._restart_camera_pipeline(problem, runtime.camera_id)

    def _supervise_audio(self, runtime: CameraRuntime) -> None:
        audio = runtime.manager.audio_task
        if (
            audio is None
            or not audio.done()
            or not runtime.include_audio
            or not runtime.video_profile.has_audio()
        ):
            return
        if not audio.cancelled() and (error := audio.exception()) is not None:
            logger.warning("Microphone stopped, starting again: %s", error)
        if self._room is not None:
            runtime.manager.restart_audio(self._room, lambda: self._running)

    # --- Local status page -------------------------------------------------------------

    def _build_health_snapshot(self) -> dict[str, Any]:
        safety = self.control.safety
        return {
            "clientVersion": __version__,
            "robotId": self._robot_id,
            "problem": self._last_claim_problem,
            "controlConnected": self._gateway.connected,
            "livekitConnected": self._livekit_connected,
            "emergencyStopped": safety.emergency,
            "stopFailed": self.control.stop_failed,
            "commandsReceived": self.control.commands_received,
            "controlDisconnects": self.stats.control_disconnects,
            "cameras": [
                {
                    "id": runtime.camera_id,
                    "state": runtime.state,
                    "frames": runtime.manager.frame_count,
                    "restarts": runtime.restart_count,
                    "lastError": runtime.last_error,
                }
                for runtime in self._camera_runtimes
            ],
        }

    # --- Used by client_media and the command line -------------------------------------

    def _media_required(self) -> bool:
        return any(
            runtime.video_profile.capture_mode() != "none" for runtime in self._camera_runtimes
        )

    def _total_camera_frames(self) -> int:
        return self.media._total_camera_frames()

    def _uses_direct_livekit_publisher(self) -> bool:
        return self.media._uses_direct_livekit_publisher()

    def _default_target_bitrate_kbps(self, runtime: CameraRuntime | None = None) -> int:
        return self.media._default_target_bitrate_kbps(runtime)

    def _resolve_target_bitrate_kbps(
        self, *, remote: int | None, configured: int | None, default: int
    ) -> int:
        return self.media._resolve_target_bitrate_kbps(
            remote=remote, configured=configured, default=default
        )

    def _effective_target_bitrate_kbps(self) -> int:
        return self.media._effective_target_bitrate_kbps()

    async def _restart_camera_pipeline(self, reason: str, camera_id: str | None = None) -> None:
        await self.media._restart_camera_pipeline(reason, camera_id)

    async def _stop_media_tasks(self) -> None:
        await self.media._stop_media_tasks()

    async def _trigger_hardware_stop(self, reason: str) -> bool:
        return await self.control.stop()


__all__ = ["BotPartyClient", "CameraRuntime", "should_emit_runtime_log"]
