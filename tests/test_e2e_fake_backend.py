"""The complete client against a server with the real payloads."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from typing import Any

import pytest
from fake_backend import FakeBackend, FakeMedia, actions_message, command_message
from fakes import FakeHardware, FakeSpeech, make_config, until

import botparty_robot.client as client_module
import botparty_robot.control as control_module
import botparty_robot.gateway as gateway_module
from botparty_robot.client import BotPartyClient
from botparty_robot.server_api import ServerApi


@pytest.fixture(autouse=True)
def fake_parts(monkeypatch) -> None:
    monkeypatch.setattr(control_module, "create_hardware", FakeHardware)
    monkeypatch.setattr(control_module, "Speech", FakeSpeech)
    monkeypatch.setattr(client_module, "Media", FakeMedia)
    monkeypatch.setattr(gateway_module.random, "uniform", lambda *_range: 0.0)


@contextlib.asynccontextmanager
async def running_client(server: FakeBackend) -> AsyncIterator[BotPartyClient]:
    client = BotPartyClient(make_config(server.url))
    task = asyncio.create_task(client.run())
    try:
        yield client
    finally:
        await client.shutdown()
        await asyncio.wait_for(task, 5)
    assert client._http_session is None or client._http_session.closed
    assert client.log_stream not in logging.getLogger("botparty").handlers


def motors(client: BotPartyClient) -> list[Any]:
    return client.control.handler.log_entries  # type: ignore[attr-defined]


def test_drive_stop_drive_emergency_stop_and_reset() -> None:
    async def scenario() -> None:
        async with FakeBackend() as server, running_client(server) as client:
            await until(lambda: server.connections == 1)
            await until(lambda: server.telemetry().get("controlConnected"))
            assert server.telemetry()["emergencyStopped"] is False
            assert motors(client) == ["stop"]  # stopped once at the start

            assert (await server.command("forward"))["status"] == "ACK"
            assert (await server.command("stop", {"reason": "Turn ended"}))["status"] == "ACK"
            assert (await server.command("forward", 120))["status"] == "ACK"
            assert motors(client) == ["stop", "forward", "stop", ("forward", 120)]

            await server.send({"event": "control:emergency-stop", "data": {"robotId": "x"}})
            refused = await server.command("forward")
            assert refused["status"] == "NACK"
            assert refused["message"] == "emergency_stopped"
            assert set(refused) == {"commandId", "status", "message"}
            await until(lambda: server.telemetry()["emergencyStopped"] is True)

            await server.send(actions_message("reset_safety"))
            await until(lambda: server.telemetry()["emergencyStopped"] is False)
            assert (await server.command("forward"))["status"] == "ACK"

            chat = {"message": "hello robot", "sender": "anna", "anonymous": False}
            assert (await server.command("chat", chat))["status"] == "ACK"
            await until(lambda: client.control.tts.spoken == ["hello robot"])  # type: ignore

    asyncio.run(scenario())


def test_emergency_stop_survives_a_reconnect_and_a_normal_stop_does_not() -> None:
    async def scenario() -> None:
        async with FakeBackend() as server, running_client(server) as client:
            await until(lambda: server.connections == 1)
            await server.command("forward")
            assert server.ws is not None
            await server.ws.close(code=1006)
            await until(lambda: server.connections == 2)
            assert motors(client)[-1] == "stop"
            assert (await server.command("forward"))["status"] == "ACK"

            await server.send({"event": "control:emergency-stop", "data": {}})
            await until(lambda: client.control.safety.emergency)
            await server.ws.close(code=1006)
            await until(lambda: server.connections == 3)
            assert (await server.command("forward"))["message"] == "emergency_stopped"
            await until(lambda: server.telemetry()["emergencyStopped"] is True)
            assert len(server.claims) == 1

    asyncio.run(scenario())


def test_signs_in_again_when_the_robot_login_has_expired() -> None:
    async def scenario() -> None:
        async with FakeBackend() as server, running_client(server):
            await until(lambda: server.connections == 1)
            server.valid_login = "another-login"
            assert server.ws is not None
            await server.ws.close(code=1006)
            await until(lambda: server.connections == 2)
            assert len(server.claims) == 2
            assert (await server.command("forward"))["status"] == "ACK"

    asyncio.run(scenario())


def test_rejected_token_is_reported_once_and_tried_again(monkeypatch, caplog) -> None:
    monkeypatch.setattr(client_module, "TOKEN_REJECTED_RETRY_SEC", 0.05)
    states: list[str] = []
    monkeypatch.setattr(client_module, "notify_systemd", states.append)

    async def scenario() -> None:
        async with FakeBackend() as server:
            server.claim_status = 401
            async with running_client(server):
                await until(lambda: len(server.claims) >= 3)
                # systemd must not restart the client because of a wrong token.
                assert states[0].startswith("READY=1")
                server.claim_status = 201
                await until(lambda: server.connections == 1)

    with caplog.at_level(logging.INFO, logger="botparty"):
        asyncio.run(scenario())
    problems = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert [record.getMessage() for record in problems] == [
        "BotParty rejected the connection code. "
        "Create a new one under Advanced on the robot's page and run: sudo botparty-robot setup"
    ]
    assert not any(record.exc_info for record in caplog.records)
    assert "The robot is online" in caplog.text


def test_server_restart_uses_the_announced_pause() -> None:
    async def scenario() -> None:
        async with FakeBackend() as server, running_client(server) as client:
            await until(lambda: server.connections == 1)
            await server.send(
                {
                    "event": "server:shutdown",
                    "data": {
                        "message": "BotParty is restarting",
                        "reason": "deploy",
                        "retryAfterMs": 1000,
                        "signal": None,
                        "ts": 1_800_000_000_000,
                    },
                }
            )
            assert server.ws is not None
            closed = asyncio.get_running_loop().time()
            await server.ws.close(code=1012, message=b"Server restarting")
            await until(lambda: server.connections == 2)
            assert asyncio.get_running_loop().time() - closed >= 0.95
            # The video has its own connection and keeps running.
            assert client.media.connected is True

    asyncio.run(scenario())


def test_replaced_client_waits_instead_of_fighting_for_the_connection() -> None:
    async def scenario() -> None:
        async with FakeBackend() as server, running_client(server):
            await until(lambda: server.connections == 1)
            assert server.ws is not None
            await server.ws.close(code=1012, message=b"Replaced by newer robot claim")
            await asyncio.sleep(1.5)
            assert server.connections == 1
            assert len(server.claims) == 1

    asyncio.run(scenario())


def test_broken_messages_do_not_end_the_connection() -> None:
    async def scenario() -> None:
        async with FakeBackend() as server, running_client(server):
            await until(lambda: server.connections == 1)
            assert server.ws is not None
            for raw in ("{", "[]", "null", '{"event": 5}', '{"event": "new:event", "data": {}}'):
                await server.ws.send_str(raw)
            await server.send({"event": "control:command", "data": {"value": 1}})
            await server.send({"event": "robot:actions", "data": {"actions": "none"}})
            await server.send({"event": "control:command", "data": {"command": "stop"}})
            message = command_message("horn", somethingNew={"a": 1}, buttonId=None)
            await server.send(message)
            assert (await server.answer(message["data"]["commandId"]))["status"] == "ACK"
            assert server.connections == 1

    asyncio.run(scenario())


def test_dashboard_actions(caplog) -> None:
    caplog.set_level(logging.INFO, logger="botparty")

    async def scenario() -> None:
        async with FakeBackend() as server, running_client(server) as client:
            await until(lambda: server.connections == 1)
            first_motors, first_speech = client.control.handler, client.control.tts
            message = actions_message(
                "update_client",
                "restart_video",
                "restart_control",
                "restart_chat",
                "something_new",
                "set_log_stream",
                durationSec=30,
            )
            message["data"]["actions"].insert(0, {"type": 5})
            await server.send(message)
            await server.send(message)  # the same actions again are not repeated
            await until(lambda: any(path == "logs" for path, _ in server.http))
            assert client.media.events.count("restart") == 1  # type: ignore[attr-defined]
            assert client.control.handler is not first_motors
            assert client.control.tts is not first_speech
            lines = next(body for path, body in server.http if path == "logs")["lines"]
            assert any("The robot is online" in line for line in lines)

    asyncio.run(scenario())


def test_reports_over_http_while_the_control_connection_is_down() -> None:
    async def scenario() -> None:
        async with FakeBackend() as server:
            client = BotPartyClient(make_config(server.url))
            server.queued_actions = actions_message("reset_safety")["data"]
            await ServerApi(client).report()
            assert server.http == []  # not signed in yet

            assert await client._claim()
            client.control.on_emergency_stop()
            await ServerApi(client).report()
            # The emergency stop sends its own telemetry, which may arrive in between.
            assert [path for path, _ in server.http if path != "telemetry"][:2] == [
                "heartbeat",
                "actions/poll",
            ]
            telemetry = next(body for path, body in server.http if path == "telemetry")
            assert telemetry["emergencyStopped"] is True
            assert None not in telemetry.values()
            await until(lambda: not client.control.safety.emergency)
            await client.shutdown()

    asyncio.run(scenario())


def test_logs_keep_coming_after_the_login_has_expired() -> None:
    async def scenario() -> None:
        async with FakeBackend() as server, running_client(server) as client:
            await until(lambda: server.connections == 1)
            server.valid_login = "expired-meanwhile"
            assert await client.api.post("robots/logs", {"lines": []}) == {"ok": True}
            assert len(server.claims) == 2
            server.valid_login = "expired-again"  # too soon for another try
            assert await client.api.post("robots/logs", {"lines": []}) is None
            assert len(server.claims) == 2

    asyncio.run(scenario())


def test_switching_off_does_not_look_like_an_emergency_stop() -> None:
    async def scenario() -> None:
        async with FakeBackend() as server:
            async with running_client(server) as client:
                await until(lambda: server.telemetry().get("controlConnected"))
                close = client.control.close

                async def close_slowly() -> None:
                    client._send_telemetry_soon()
                    await asyncio.sleep(0.05)
                    await close()

                client.control.close = close_slowly  # type: ignore[method-assign]
            assert client.control.safety.emergency
            assert server.telemetry()["emergencyStopped"] is False
            posted = [body for path, body in server.http if path == "telemetry"]
            assert not any(body["emergencyStopped"] for body in posted)

    asyncio.run(scenario())


def test_the_owner_is_told_why_the_motors_do_not_work(monkeypatch) -> None:
    def broken(_config: Any) -> Any:
        raise RuntimeError("No Arduino found.")

    monkeypatch.setattr(control_module, "create_hardware", broken)

    async def scenario() -> None:
        async with FakeBackend() as server, running_client(server):
            await until(lambda: server.telemetry().get("motorProblem") == "No Arduino found.")

    asyncio.run(scenario())


def test_video_follows_the_server_and_ends_with_a_withdrawn_token() -> None:
    async def scenario() -> None:
        async with FakeBackend() as server, running_client(server) as client:
            events = client.media.events  # type: ignore[attr-defined]
            await until(lambda: server.telemetry().get("livekitConnected"))
            assert events == [(None, ""), "run"]

            stream = {"targetBitrateKbps": 500, "activeCameraId": "Rear", "cameras": []}
            stream |= {"sendCameras": "ONE", "pictures": {"rear": "SMOOTH"}}
            stream["efficiencyMode"] = False
            await server.send(actions_message(stream=stream))
            await until(lambda: events[-1] == (500, "rear"))
            assert client.media.choice == ({"rear": "SMOOTH"}, True, False)  # type: ignore[attr-defined]
            assert server.telemetry()["cameras"][0]["id"] == "front"

            server.claim_status = 401
            server.valid_login = "another-login"
            assert server.ws is not None
            await server.ws.close(code=1006)
            await until(lambda: events[-1] == "end")
            assert client.media.connected is False

    asyncio.run(scenario())
