from __future__ import annotations

import asyncio
import contextlib
import itertools
import threading
import weakref
from collections import deque
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import FakeHardware, FakeSpeech, make_config, until

import botparty_robot.control as control_module
from botparty_robot.client import BotPartyClient
from botparty_robot.client_state import QueuedHardwareCommand
from botparty_robot.command_queue import HardwareCommandQueue
from botparty_robot.control import RobotControl
from botparty_robot.protocol import ControlCommand


class Robot:
    """A RobotControl with fake motors, a running command loop and recorded answers."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, deadline_ms: int = 5_000) -> None:
        self.hardware = FakeHardware()
        self.speech = FakeSpeech()
        self.answers: dict[str, dict[str, Any]] = {}
        self.emergency_changes: list[bool] = []
        monkeypatch.setattr(control_module, "create_hardware", lambda _config: self.hardware)
        monkeypatch.setattr(control_module, "Speech", lambda _config: self.speech)
        config = make_config()
        config.safety.max_run_time_ms = deadline_ms
        self.control = RobotControl(
            config,
            send_event=self._send,
            on_emergency_change=lambda: self.emergency_changes.append(
                self.control.safety.emergency
            ),
        )

    async def _send(self, event: str, data: dict[str, Any]) -> bool:
        assert event == "control:ack"
        assert data["commandId"] not in self.answers, "answered twice"
        self.answers[data["commandId"]] = data
        return True

    async def __aenter__(self) -> Robot:
        self.loops = [
            asyncio.create_task(self.control.command_loop()),
            asyncio.create_task(self.control.speech_loop()),
        ]
        return self

    async def __aexit__(self, *_exc: object) -> None:
        self.hardware.release_command.set()
        for loop in self.loops:
            loop.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await loop

    def press(self, command: str, value: Any = None) -> str:
        command_id = f"{command}-{self.control.commands_received}"
        self.control.on_command(ControlCommand(command=command, command_id=command_id, value=value))
        return command_id

    async def answer(self, command_id: str) -> dict[str, Any]:
        await until(lambda: command_id in self.answers)
        return self.answers[command_id]

    async def do(self, command: str, value: Any = None) -> dict[str, Any]:
        return await self.answer(self.press(command, value))


def test_drives_again_after_a_normal_stop(monkeypatch) -> None:
    async def scenario() -> None:
        async with Robot(monkeypatch) as robot:
            answer = await robot.do("forward")
            assert answer == {"commandId": "forward-0", "status": "ACK"}
            assert (await robot.do("stop", {"reason": "Turn ended"}))["status"] == "ACK"
            assert (await robot.do("left"))["status"] == "ACK"
            assert robot.hardware.log_entries == ["forward", "stop", "left"]

    asyncio.run(scenario())


def test_slider_values_and_own_buttons_reach_the_robot(monkeypatch) -> None:
    async def scenario() -> None:
        async with Robot(monkeypatch) as robot:
            await robot.do("speed", 180)
            await robot.do("speed", "fast")
            await robot.do("forward", 120)
            await robot.do("horn")
            assert (await robot.do("dance"))["message"] == "unsupported_command"
            assert robot.hardware.log_entries == [
                ("speed", 180),
                ("speed", "fast"),
                ("forward", 120),
                "horn",
            ]

    asyncio.run(scenario())


def test_stops_when_no_fresh_drive_command_arrives(monkeypatch) -> None:
    async def scenario() -> None:
        async with Robot(monkeypatch, deadline_ms=100) as robot:
            for _ in range(4):
                await robot.do("forward")
                await asyncio.sleep(0.05)
            assert "stop" not in robot.hardware.log_entries
            await until(lambda: robot.hardware.log_entries[-1] == "stop")
            await robot.do("horn")
            await asyncio.sleep(0.15)
            assert robot.hardware.log_entries[-1] == "horn"

    asyncio.run(scenario())


def test_movement_names_get_the_deadline_even_if_the_driver_does_not_list_them(
    monkeypatch,
) -> None:
    async def scenario() -> None:
        async with Robot(monkeypatch, deadline_ms=50) as robot:
            robot.hardware.is_motion_command = lambda _command: False  # type: ignore[method-assign]
            await robot.do("forward")
            await until(lambda: robot.hardware.log_entries == ["forward", "stop"])

    asyncio.run(scenario())


def test_stop_wins_over_queued_and_running_motion(monkeypatch) -> None:
    async def scenario() -> None:
        async with Robot(monkeypatch) as robot:
            robot.hardware.release_command.clear()
            running = robot.press("forward")
            await until(robot.hardware.command_started.is_set)
            waiting = robot.press("left")
            stop = robot.press("stop")
            # Pressed after the stop, so this one counts.
            after = robot.press("right")
            assert (await robot.answer(stop))["status"] == "ACK"
            robot.hardware.release_command.set()

            assert (await robot.answer(waiting))["message"] == "stopped"
            assert (await robot.answer(running))["message"] == "stopped"
            assert (await robot.answer(after))["status"] == "ACK"
            # The late write of "forward" is followed by another stop before "right" runs.
            # A driver may stop more than once.
            steps = [name for name, _ in itertools.groupby(robot.hardware.log_entries)]
            assert steps == ["stop", "forward", "stop", "right"]

    asyncio.run(scenario())


def test_only_the_newest_drive_command_waits_and_old_ones_are_dropped(monkeypatch) -> None:
    monkeypatch.setattr(control_module, "MAX_QUEUE_AGE_SEC", 0.05)

    async def scenario() -> None:
        async with Robot(monkeypatch) as robot:
            robot.hardware.release_command.clear()
            horn = robot.press("horn")
            await until(robot.hardware.command_started.is_set)
            first, second = robot.press("forward"), robot.press("left")
            assert (await robot.answer(first))["message"] == "replaced"
            await asyncio.sleep(0.1)
            robot.hardware.release_command.set()
            assert (await robot.answer(horn))["status"] == "ACK"
            assert (await robot.answer(second))["message"] == "too_late"
            assert robot.hardware.log_entries == ["horn"]

    asyncio.run(scenario())


def test_emergency_stop_stays_until_it_is_reset(monkeypatch) -> None:
    async def scenario() -> None:
        async with Robot(monkeypatch) as robot:
            await robot.do("forward")
            robot.control.on_emergency_stop()
            for command in ("forward", "horn"):
                assert (await robot.do(command))["message"] == "emergency_stopped"
            assert (await robot.do("stop"))["status"] == "ACK"
            assert (await robot.do("forward"))["message"] == "emergency_stopped"
            await robot.control.restart_hardware()
            assert (await robot.do("forward"))["message"] == "emergency_stopped"

            await robot.control.reset_emergency_stop(robot.control.emergency_count)
            assert (await robot.do("forward"))["status"] == "ACK"
            assert robot.emergency_changes == [True, False]

    asyncio.run(scenario())


def test_waiting_reset_does_not_cancel_a_later_emergency_stop(monkeypatch) -> None:
    async def scenario() -> None:
        async with Robot(monkeypatch) as robot:
            client: Any = SimpleNamespace(
                control=robot.control, _seen_action_ids=deque(), _action_lock=asyncio.Lock()
            )
            client._run_actions = BotPartyClient._run_actions.__get__(client)
            client._run_action = BotPartyClient._run_action.__get__(client)
            reset = {"type": "reset_safety", "createdAt": "2027-01-02T10:00:00.000Z"}
            actions = {"robotId": "x", "actions": [{"id": "1", **reset}, {"id": "2", **reset}]}

            robot.control.on_emergency_stop()
            BotPartyClient.on_actions(client, actions)
            robot.control.on_emergency_stop()
            await asyncio.sleep(0.2)
            assert robot.control.safety.emergency

    asyncio.run(scenario())


def test_reset_does_not_cancel_a_new_emergency_stop(monkeypatch) -> None:
    async def scenario() -> None:
        async with Robot(monkeypatch) as robot:
            robot.control.on_emergency_stop()
            original = robot.hardware.emergency_stop
            loop = asyncio.get_running_loop()

            def press_again() -> None:
                pressed = threading.Event()

                def press() -> None:
                    robot.control.on_emergency_stop()
                    pressed.set()

                loop.call_soon_threadsafe(press)
                assert pressed.wait(2)
                original()

            robot.hardware.emergency_stop = press_again  # type: ignore[method-assign]
            with pytest.raises(RuntimeError, match="pressed again"):
                await robot.control.reset_emergency_stop(robot.control.emergency_count)
            assert robot.control.safety.emergency

    asyncio.run(scenario())


def test_failed_stop_blocks_driving_until_a_retry_works(monkeypatch) -> None:
    async def scenario() -> None:
        async with Robot(monkeypatch) as robot:
            robot.hardware.stop_error = OSError("cable")
            assert (await robot.do("stop"))["message"] == "stop_unconfirmed"
            assert (await robot.do("forward"))["message"] == "stopped"
            robot.hardware.stop_error = None
            await robot.control.retry_hardware()
            assert not robot.control.stop_failed
            assert (await robot.do("forward"))["status"] == "ACK"

    asyncio.run(scenario())


def test_hanging_stop_is_reported_and_blocks_commands_until_it_is_done(monkeypatch) -> None:
    monkeypatch.setattr(control_module, "STOP_TIMEOUT_SEC", 0.05)

    async def scenario() -> None:
        async with Robot(monkeypatch) as robot:
            release = threading.Event()
            robot.hardware.emergency_stop = lambda: release.wait(5)  # type: ignore
            assert (await robot.do("stop"))["message"] == "stop_unconfirmed"
            horn = robot.press("horn")
            await asyncio.sleep(0.05)
            assert robot.hardware.log_entries == []
            release.set()
            assert (await robot.answer(horn))["status"] == "ACK"

    asyncio.run(scenario())


def test_failing_command_is_answered_and_the_next_one_runs(monkeypatch) -> None:
    async def scenario() -> None:
        async with Robot(monkeypatch) as robot:
            robot.hardware.command_error = OSError("cable")
            assert (await robot.do("forward"))["message"] == "hardware_error"
            robot.hardware.command_error = None
            assert (await robot.do("forward"))["status"] == "ACK"

    asyncio.run(scenario())


def test_motors_that_did_not_start_are_tried_again(monkeypatch) -> None:
    async def scenario() -> None:
        async with Robot(monkeypatch) as robot:

            def broken(_config: Any) -> Any:
                raise RuntimeError("no such port")

            monkeypatch.setattr(control_module, "create_hardware", broken)
            await robot.control.restart_hardware()
            assert (await robot.do("forward"))["message"] == "unsupported_command"
            monkeypatch.setattr(control_module, "create_hardware", lambda _config: FakeHardware())
            robot.control._next_hardware_try = 0.0
            await robot.control.retry_hardware()
            assert (await robot.do("forward"))["status"] == "ACK"

    asyncio.run(scenario())


def test_a_function_that_hangs_does_not_block_the_dashboard(monkeypatch) -> None:
    monkeypatch.setattr(control_module, "BUSY_TIMEOUT_SEC", 0.05)

    async def scenario() -> None:
        async with Robot(monkeypatch) as robot:
            robot.hardware.release_command.clear()
            robot.press("horn")
            await until(robot.hardware.command_started.is_set)
            with pytest.raises(RuntimeError, match="still running"):
                await robot.control.restart_hardware()
            robot.hardware.release_command.set()
            await robot.control.restart_hardware()

    asyncio.run(scenario())


def test_the_old_driver_is_gone_before_the_new_one_starts(monkeypatch) -> None:
    async def scenario() -> None:
        async with Robot(monkeypatch) as robot:
            old = weakref.ref(robot.hardware)
            alive: list[bool] = []

            def create(_config: Any) -> FakeHardware:
                alive.append(old() is not None)
                return FakeHardware()

            monkeypatch.setattr(control_module, "create_hardware", create)
            del robot.hardware
            await robot.control.restart_hardware()
            assert alive == [False]
            robot.hardware = robot.control.handler  # type: ignore[assignment]

    asyncio.run(scenario())


def test_nothing_moves_after_close(monkeypatch) -> None:
    async def scenario() -> None:
        async with Robot(monkeypatch) as robot:
            await robot.control.close()
            assert (await robot.do("forward"))["message"] == "emergency_stopped"

    asyncio.run(scenario())


def test_chat_and_say_commands_are_spoken(monkeypatch) -> None:
    async def scenario() -> None:
        async with Robot(monkeypatch) as robot:
            chat = {"message": "hello", "sender": "anna", "anonymous": False}
            assert (await robot.do("chat", chat))["status"] == "ACK"
            assert (await robot.do("chat", {**chat, "message": ".quiet"}))["status"] == "ACK"
            await robot.do("say", "good morning")
            await robot.do("say:Welcome")
            assert (await robot.do("say", ""))["message"] == "tts_empty"
            await until(lambda: len(robot.speech.spoken) == 3)
            assert robot.speech.spoken == ["hello", "good morning", "Welcome"]
            assert robot.speech.senders[0] == "anna"

            await robot.do("tts:volume", {"level": 130})
            assert robot.speech.volume == 100
            assert (await robot.do("tts.volume", "loud"))["message"] == "invalid_volume"
            await robot.do("tts:mute")
            await robot.do("chat", chat)
            assert len(robot.speech.spoken) == 3
            await robot.do("tts.unmute")
            assert robot.speech.enabled

    asyncio.run(scenario())


def test_queue_is_bounded_and_keeps_other_commands_in_order() -> None:
    def item(name: str, motion_id: int | None = None) -> QueuedHardwareCommand:
        return QueuedHardwareCommand(ControlCommand(command=name), 0.0, motion_id)

    async def scenario() -> None:
        queue = HardwareCommandQueue(2)
        horn, forward, left = item("horn"), item("forward", 1), item("left", 2)
        assert queue.offer(horn) == (True, [])
        assert queue.offer(forward) == (True, [])
        assert queue.offer(left) == (True, [forward])
        assert queue.offer(item("lights")) == (False, [])
        assert queue.cancel_motion() == [left]
        assert await queue.get() is horn
        assert len(queue) == 0

    asyncio.run(scenario())
