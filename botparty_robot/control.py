"""Runs commands on the robot and makes sure it always stops."""

from __future__ import annotations

import asyncio
import gc
import time
from collections.abc import Callable, Coroutine
from typing import Any

from .client_state import QueuedHardwareCommand, logger, run_in_background
from .command_queue import HardwareCommandQueue
from .config import RobotConfig
from .hardware import create_hardware
from .hardware.base import BaseHardware
from .hardware.common import MOTION_COMMANDS, canonical_command
from .protocol import ControlAck, ControlCommand
from .safety import HardwareCommandCancelled, SafetyController, SafetyLatchedError
from .speech import Speech
from .ws_protocol import WS_EVENTS

MAX_QUEUE_AGE_SEC = 1.0
STOP_TIMEOUT_SEC = 1.0
CLOSE_TIMEOUT_SEC = 3.0
HARDWARE_RETRY_SEC = 5.0
BUSY_TIMEOUT_SEC = 3.0
MAX_WAITING_COMMANDS = 64
MAX_WAITING_MESSAGES = 20

SAY_COMMANDS = {"say", "speak", "tts", "tts:say"}
MUTE_COMMANDS = {"tts:mute", "tts_mute", "mute_tts"}
UNMUTE_COMMANDS = {"tts:unmute", "tts_unmute", "unmute_tts"}
VOLUME_COMMANDS = {"tts:volume", "tts_volume", "volume_tts"}
SAY_PREFIXES = ("tts:say:", "tts.say:", "say:", "speak:")


class MissingHardware(BaseHardware):
    """Stands in for a motor driver that did not start: every command is refused."""

    def supports_command(self, command: str) -> bool:
        return False

    def on_command(self, command: str, value: Any = None) -> None:
        raise RuntimeError("the motors are not available")

    def emergency_stop(self) -> None:
        pass


def speech_text(value: Any) -> tuple[str, dict[str, Any]]:
    """Split a chat or say value into the text and what is known about the sender."""

    if isinstance(value, dict):
        text = next((value[key] for key in ("message", "text", "value") if value.get(key)), "")
        return str(text).strip(), value
    return ("" if value is None else str(value).strip()), {}


def volume_level(value: Any) -> int | None:
    if isinstance(value, dict):
        value = value.get("level", value.get("volume", value.get("value")))
    try:
        return max(0, min(int(value), 100))
    except (TypeError, ValueError, OverflowError):
        return None


class RobotControl:
    def __init__(
        self,
        config: RobotConfig,
        *,
        send_event: Callable[[str, dict[str, Any]], Coroutine[Any, Any, bool]],
        on_emergency_change: Callable[[], None],
    ) -> None:
        self.config = config
        self._hardware_problem = ""
        self._next_hardware_try = 0.0
        self.handler = self._start_hardware()
        self.tts = Speech(config)
        self.safety = SafetyController()
        self.commands_received = 0
        self.stop_failed = False
        self._send_event = send_event
        self._on_emergency_change = on_emergency_change
        self._queue = HardwareCommandQueue(MAX_WAITING_COMMANDS)
        self._hardware_lock = asyncio.Lock()
        self._motion_id = 0
        self._emergency_count = 0
        self._deadline: asyncio.TimerHandle | None = None
        self._stop_worker: asyncio.Task[bool] | None = None
        self._speech: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue(
            MAX_WAITING_MESSAGES
        )

    # --- Incoming messages -------------------------------------------------------------

    def on_command(self, command: ControlCommand) -> None:
        self.commands_received += 1
        name = canonical_command(command.command)
        if name == "stop":
            self._halt()
            run_in_background(self._finish_stop(command), "Stop")
        elif name == "chat":
            self._speak_chat(command)
            self._ack(command)
        elif not self._handle_speech_command(command):
            self._queue_hardware_command(command)

    def on_emergency_stop(self) -> None:
        logger.warning("Emergency stop")
        self._emergency_count += 1
        self._halt(emergency=True)
        run_in_background(self._apply_stop(), "Emergency stop")
        self._on_emergency_change()

    # --- Hardware commands -------------------------------------------------------------

    def _queue_hardware_command(self, command: ControlCommand) -> None:
        if self.safety.emergency:
            self._nack(command, "emergency_stopped")
            return
        if not self.handler.supports_command(command.command):
            logger.info("This robot has no command %r", command.command)
            self._nack(command, "unsupported_command")
            return

        item = QueuedHardwareCommand(command, received_at=time.monotonic())
        if self._is_motion(command.command):
            self._motion_id += 1
            item.motion_id = self._motion_id
        accepted, replaced = self._queue.offer(item)
        for old in replaced:
            self._nack(old.command, "replaced")
        if not accepted:
            self._nack(command, "queue_full")
        elif item.motion_id is not None:
            self._set_deadline()

    def _is_motion(self, command: str) -> bool:
        return canonical_command(command) in MOTION_COMMANDS or self.handler.is_motion_command(
            command
        )

    async def command_loop(self) -> None:
        while True:
            await self._run_command(await self._queue.get())

    async def _run_command(self, item: QueuedHardwareCommand) -> None:
        command = item.command
        async with self._hardware_lock:
            await self._wait_for_running_stop()
            if item.motion_id is not None:
                if item.motion_id != self._motion_id:
                    self._nack(command, "replaced")
                    return
                if time.monotonic() - item.received_at > MAX_QUEUE_AGE_SEC:
                    self._nack(command, "too_late")
                    return
            try:
                await asyncio.to_thread(
                    self.handler.execute,
                    self.safety.issue_permit(),
                    command.command,
                    command.value,
                    command.metadata,
                )
            except SafetyLatchedError:
                self._nack(command, "stopped")
            except HardwareCommandCancelled:
                self._nack(command, "stopped")
                # The command may have written to the motors after the stop did.
                await self._wait_for_running_stop()
                await self._apply_stop()
            except Exception as exc:
                logger.warning("Command %r failed: %s", command.command, exc)
                self._nack(command, "hardware_error")
            else:
                self._ack(command)

    # --- Stopping ----------------------------------------------------------------------

    def _set_deadline(self) -> None:
        self._clear_deadline()
        self._deadline = asyncio.get_running_loop().call_later(
            self.config.safety.max_run_time_ms / 1000, self._deadline_passed
        )

    def _clear_deadline(self) -> None:
        if self._deadline is not None:
            self._deadline.cancel()
            self._deadline = None

    def _deadline_passed(self) -> None:
        logger.info("No new drive command arrived, stopping")
        self._halt()
        run_in_background(self._apply_stop(), "Stop")

    def _halt(self, *, emergency: bool = False) -> None:
        """Cancel everything that moves. Runs at once, before any later command is read."""

        self.safety.stop(emergency=emergency)
        self._motion_id += 1
        self._clear_deadline()
        for item in self._queue.cancel_motion():
            self._nack(item.command, "stopped")

    async def stop(self, *, emergency: bool = False) -> bool:
        """Stop the motors. True once the driver has confirmed it."""

        self._halt(emergency=emergency)
        return await self._apply_stop()

    async def _finish_stop(self, command: ControlCommand) -> None:
        if await self._apply_stop():
            self._ack(command)
        else:
            self._nack(command, "stop_unconfirmed")

    async def _apply_stop(self) -> bool:
        if self._stop_worker is None or self._stop_worker.done():
            self._stop_worker = run_in_background(self._stop_hardware(), "Stop")
        worker = self._stop_worker
        done, _ = await asyncio.wait({worker}, timeout=STOP_TIMEOUT_SEC)
        if not done:
            logger.error("The motors did not confirm the stop in time")
            return False
        return worker.result()

    async def _stop_hardware(self) -> bool:
        try:
            await asyncio.to_thread(self.handler.emergency_stop)
        except Exception as exc:
            if not self.stop_failed:
                logger.error("The motors could not be stopped, trying again: %s", exc)
            self.stop_failed = True
            return False
        self.stop_failed = False
        self.safety.rearm()
        return True

    async def _wait_for_running_stop(self) -> None:
        if self._stop_worker is not None and not self._stop_worker.done():
            await asyncio.wait({self._stop_worker})

    async def retry_hardware(self) -> None:
        """Called every second. Repeats a failed stop and looks for motors that did not start."""

        if self.stop_failed:  # commands stay blocked until the stop has worked
            await self.stop()
        elif isinstance(self.handler, MissingHardware) and (
            time.monotonic() >= self._next_hardware_try
        ):
            async with self._hardware_lock:
                if isinstance(self.handler, MissingHardware):  # not found in the meantime
                    self.handler = await asyncio.to_thread(self._start_hardware)

    @property
    def problem(self) -> str:
        """Why the motors do not work, for the owner. Empty if they do."""

        if self.stop_failed:
            return "The motors did not confirm the stop."
        return self._hardware_problem

    def _start_hardware(self) -> BaseHardware:
        """Start the motor driver. A robot with a broken driver still streams video."""

        try:
            handler = create_hardware(self.config)
        except Exception as exc:
            if str(exc) != self._hardware_problem:
                logger.error("The motors could not be started: %s", exc)
            self._hardware_problem = str(exc)
            self._next_hardware_try = time.monotonic() + HARDWARE_RETRY_SEC
            return MissingHardware(self.config)
        if self._hardware_problem:
            logger.info("The motors are ready")
            self._hardware_problem = ""
        return handler

    @property
    def emergency_count(self) -> int:
        return self._emergency_count

    async def reset_emergency_stop(self, count: int) -> None:
        """Releases no emergency stop that was pressed after ``count`` of them."""

        if not await self.stop():
            raise RuntimeError("the motors did not confirm the stop")
        if count != self._emergency_count:
            raise RuntimeError("the emergency stop was pressed again")
        self.safety.reset()
        logger.info("Emergency stop released")
        self._on_emergency_change()

    async def restart_hardware(self) -> None:
        await self.stop()
        try:
            await asyncio.wait_for(self._hardware_lock.acquire(), BUSY_TIMEOUT_SEC)
        except TimeoutError:
            raise RuntimeError(
                "a command is still running. Restart the robot if it does not end"
            ) from None
        try:
            await self._close_handler()
            # Let go of the old robot.py first: its pins are only free once it is gone.
            self.handler = MissingHardware(self.config)
            gc.collect()
            self.handler = await asyncio.to_thread(self._start_hardware)
        finally:
            self._hardware_lock.release()
        await self.stop()

    async def close(self) -> None:
        """Stop for good: nothing may move once the client shuts down."""

        await self.stop(emergency=True)
        await self._close_handler()

    async def _close_handler(self) -> None:
        try:
            await asyncio.wait_for(asyncio.to_thread(self.handler.close), CLOSE_TIMEOUT_SEC)
        except Exception as exc:
            logger.error("The motor driver could not be closed: %s", exc or type(exc).__name__)

    # --- Speech ------------------------------------------------------------------------

    def _speak_chat(self, command: ControlCommand) -> None:
        text, sender = speech_text(command.value)
        if text and not text.startswith(".") and self.tts.can_handle():
            self._queue_speech(text, {**command.metadata, **sender})

    def _handle_speech_command(self, command: ControlCommand) -> bool:
        raw = command.command.strip()
        name = raw.lower().replace("tts.", "tts:")
        if name in MUTE_COMMANDS:
            self.tts.mute()
            while not self._speech.empty():
                self._speech.get_nowait()
        elif name in UNMUTE_COMMANDS:
            self.tts.unmute()
        elif name in VOLUME_COMMANDS:
            level = volume_level(command.value)
            if level is None:
                self._nack(command, "invalid_volume")
                return True
            self.tts.set_volume(level)
        else:
            prefix = next((item for item in SAY_PREFIXES if raw.lower().startswith(item)), None)
            if prefix is None and name not in SAY_COMMANDS:
                return False
            text, sender = speech_text(raw[len(prefix) :] if prefix else command.value)
            if not self._queue_speech(text, {**command.metadata, **sender}):
                self._nack(command, self.tts.last_rejection_code or "not_spoken")
                return True
        self._ack(command)
        return True

    def _queue_speech(self, text: str, metadata: dict[str, Any]) -> bool:
        user = metadata.get("user")
        if isinstance(user, dict):
            metadata["sender"] = metadata.get("sender") or user.get("username")
            metadata.setdefault("anonymous", bool(user.get("isGuest")))
        if self._speech.full() or not self.tts.should_speak(text, metadata):
            return False
        self._speech.put_nowait((text, metadata))
        return True

    async def speech_loop(self) -> None:
        while True:
            text, metadata = await self._speech.get()
            if not self.tts.can_handle():
                continue
            try:
                await asyncio.to_thread(self.tts.run_say, text, metadata)
            except Exception as exc:
                logger.warning("Speaking failed: %s", exc)

    def restart_speech(self) -> None:
        self.tts.cancel_active()
        self.tts = Speech(self.config)

    # --- Answers to the server ---------------------------------------------------------

    def _ack(self, command: ControlCommand) -> None:
        self._answer(command, ControlAck(command_id=command.command_id or "", status="ACK"))

    def _nack(self, command: ControlCommand, message: str) -> None:
        self._answer(
            command,
            ControlAck(command_id=command.command_id or "", status="NACK", message=message),
        )

    def _answer(self, command: ControlCommand, ack: ControlAck) -> None:
        if command.command_id:
            run_in_background(
                self._send_event(
                    WS_EVENTS["CONTROL_ACK"], ack.model_dump(by_alias=True, exclude_none=True)
                ),
                "Answer to a command",
            )
