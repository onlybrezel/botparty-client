from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from fakes import make_config

from botparty_robot.auth import (
    TOKEN_REJECTED_MESSAGE,
    AuthFailure,
    ClientAuthenticator,
)
from botparty_robot.protocol import ClaimResponse

# What RobotRuntimeService.claim() returns.
CLAIM = {
    "robotId": "0b8f7a56-6f0c-4c0e-9d53-6f6c40b1a111",
    "token": "livekit-secret",
    "robotAuthToken": "robot-auth-secret",
    "livekitUrl": "wss://botparty.live/rtc",
    "ingress": None,
    "stream": {
        "targetBitrateKbps": None,
        "activeCameraId": "front",
        "cameras": [{"id": "x" * 64, "label": "OBS"}],
    },
}


class Session:
    def __init__(self, status: int = 201, body: bytes = b"", error: Exception | None = None):
        self.status = status
        self.body = body
        self.error = error
        self.sent: dict[str, Any] = {}

    def post(self, url: str, *, json: dict[str, Any], **_options: Any) -> Session:
        self.sent = {"url": url, "json": json}
        if self.error is not None:
            raise self.error
        return self

    async def __aenter__(self) -> Session:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    async def read(self) -> bytes:
        return self.body


def claim(session: Session, **server: Any) -> ClaimResponse | AuthFailure:
    authenticator = ClientAuthenticator(make_config(**server), lambda: session)  # type: ignore
    return asyncio.run(authenticator.claim())


def test_reads_the_real_claim_answer() -> None:
    session = Session(body=json.dumps(CLAIM).encode())
    result = claim(session)
    assert isinstance(result, ClaimResponse)
    assert result.robot_id == CLAIM["robotId"]
    assert result.livekit_url == "wss://botparty.live"
    assert result.stream is not None
    assert (result.stream.target_bitrate_kbps, result.stream.active_camera_id) == (None, "front")
    assert session.sent == {
        "url": "https://botparty.live/api/v1/robots/claim",
        "json": {
            "claimToken": "claim-token-for-tests",
            "deviceKey": "d" * 64,
        },
    }


@pytest.mark.parametrize("status", [401, 403])
def test_wrong_token_says_what_to_do(status: int) -> None:
    assert claim(Session(status)) == AuthFailure("token_rejected", TOKEN_REJECTED_MESSAGE)
    assert TOKEN_REJECTED_MESSAGE == (
        "BotParty rejected the connection code. "
        "Create a new one under Advanced on the robot's page and run: sudo botparty-robot setup"
    )


def test_a_blocked_robot_is_told_why() -> None:
    offline = b'{"message": "A moderator took this robot offline.", "statusCode": 403}'
    assert claim(Session(403, offline)) == AuthFailure(
        "token_rejected", "A moderator took this robot offline."
    )
    other_device = b'{"message": "Claim token is bound to a different robot device"}'
    assert claim(Session(403, other_device)) == AuthFailure(
        "token_rejected", TOKEN_REJECTED_MESSAGE
    )


@pytest.mark.parametrize(
    ("session", "code"),
    [
        (Session(302), "unreachable"),
        (Session(502), "unreachable"),
        (Session(error=TimeoutError("sensitive")), "unreachable"),
        (Session(body=b"<html>"), "bad_response"),
        (Session(body=b"x" * 200_000), "bad_response"),
        (Session(body=json.dumps({**CLAIM, "token": ""}).encode()), "bad_response"),
        (
            Session(body=json.dumps({**CLAIM, "livekitUrl": "ws://botparty.live"}).encode()),
            "bad_response",
        ),
    ],
)
def test_other_problems_are_told_apart_without_leaking_details(session: Session, code: str) -> None:
    result = claim(session, allow_insecure=False)
    assert isinstance(result, AuthFailure)
    assert result.code == code
    assert "secret" not in result.detail and "sensitive" not in result.detail
