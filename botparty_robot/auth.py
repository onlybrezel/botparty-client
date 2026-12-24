"""Signs the robot in with its claim token."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

import aiohttp

from . import settings
from .config import RobotConfig
from .protocol import MAX_CLAIM_RESPONSE_BYTES, ClaimResponse, parse_json

TOKEN_REJECTED_MESSAGE = (
    "BotParty rejected the token. "
    "Create a new one in the dashboard and run: sudo botparty-robot setup"
)


@dataclass(frozen=True, slots=True)
class AuthResult:
    token: str
    robot_id: str
    livekit_url: str
    publish_tokens: dict[str, str]
    robot_auth_token: str
    target_bitrate_kbps: int | None


@dataclass(frozen=True, slots=True)
class AuthFailure:
    code: Literal["token_rejected", "unreachable", "bad_response"]
    detail: str


def clean_livekit_url(url: str, *, allow_insecure: bool) -> str:
    """LiveKit adds /rtc itself, so a URL that already ends with it has to be shortened."""

    cleaned = url.strip().rstrip("/").removesuffix("/rtc")
    parsed = urlsplit(cleaned)
    if parsed.hostname and (parsed.scheme == "wss" or (parsed.scheme == "ws" and allow_insecure)):
        return cleaned
    raise ValueError("The server sent a LiveKit address that is not encrypted (wss://).")


class ClientAuthenticator:
    def __init__(self, config: RobotConfig, session: Callable[[], aiohttp.ClientSession]) -> None:
        self._config = config
        self._session = session

    async def claim(
        self, *, publish_camera_ids: list[str] | None = None
    ) -> AuthResult | AuthFailure:
        body: dict[str, object] = {
            "claimToken": settings.claim_token(self._config),
            "deviceKey": settings.device_key(self._config),
        }
        if publish_camera_ids:
            body["publishCameraIds"] = publish_camera_ids
        try:
            async with self._session().post(
                f"{settings.server_url(self._config)}/api/v1/robots/claim",
                json=body,
                timeout=aiohttp.ClientTimeout(total=10),
                allow_redirects=False,
            ) as response:
                if response.status in (401, 403):
                    return AuthFailure("token_rejected", TOKEN_REJECTED_MESSAGE)
                if response.status not in (200, 201):
                    return AuthFailure(
                        "unreachable", f"The BotParty server answered with HTTP {response.status}."
                    )
                raw = await response.content.read(MAX_CLAIM_RESPONSE_BYTES + 1)
        except (aiohttp.ClientError, OSError, TimeoutError) as exc:
            return AuthFailure(
                "unreachable", f"The BotParty server cannot be reached ({type(exc).__name__})."
            )
        try:
            claim = ClaimResponse.model_validate(parse_json(raw))
        except ValueError:
            return AuthFailure("bad_response", "The BotParty server sent an unreadable answer.")
        try:
            livekit_url = clean_livekit_url(
                claim.livekit_url, allow_insecure=settings.allow_insecure(self._config)
            )
        except ValueError as exc:
            return AuthFailure("bad_response", str(exc))
        return AuthResult(
            token=claim.token,
            robot_id=claim.robot_id,
            livekit_url=livekit_url,
            publish_tokens=claim.publish_tokens,
            robot_auth_token=claim.robot_auth_token,
            target_bitrate_kbps=claim.stream.target_bitrate_kbps if claim.stream else None,
        )
