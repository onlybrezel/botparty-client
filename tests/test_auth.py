from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from fakes import make_config

from botparty_robot.auth import (
    TOKEN_REJECTED_MESSAGE,
    AuthFailure,
    AuthResult,
    ClientAuthenticator,
)

# What RobotRuntimeService.claim() returns.
CLAIM = {
    "robotId": "0b8f7a56-6f0c-4c0e-9d53-6f6c40b1a111",
    "token": "livekit-secret",
    "robotAuthToken": "robot-auth-secret",
    "publishTokens": {},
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

    @property
    def content(self) -> Session:
        return self

    async def read(self, limit: int) -> bytes:
        return self.body[:limit]


def claim(session: Session, **server: Any) -> AuthResult | AuthFailure:
    authenticator = ClientAuthenticator(make_config(**server), lambda: session)  # type: ignore
    return asyncio.run(authenticator.claim(publish_camera_ids=["front"]))


def test_reads_the_real_claim_answer() -> None:
    session = Session(body=json.dumps(CLAIM).encode())
    result = claim(session)
    assert isinstance(result, AuthResult)
    assert result.robot_id == CLAIM["robotId"]
    assert result.livekit_url == "wss://botparty.live"
    assert result.target_bitrate_kbps is None
    assert session.sent == {
        "url": "https://botparty.live/api/v1/robots/claim",
        "json": {
            "claimToken": "claim-token-for-tests",
            "deviceKey": "d" * 64,
            "publishCameraIds": ["front"],
        },
    }


@pytest.mark.parametrize("status", [401, 403])
def test_wrong_token_says_what_to_do(status: int) -> None:
    assert claim(Session(status)) == AuthFailure("token_rejected", TOKEN_REJECTED_MESSAGE)
    assert TOKEN_REJECTED_MESSAGE == (
        "BotParty rejected the token. "
        "Create a new one in the dashboard and run: sudo botparty-robot setup"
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
