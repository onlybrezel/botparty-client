"""Signs the robot in with its claim token."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

import aiohttp

from .config import RobotConfig
from .protocol import ClaimResponse, parse_json
from .redaction import redact_text

TOKEN_REJECTED_MESSAGE = (
    "BotParty rejected the connection code. "
    "Create a new one under Advanced on the robot's page and run: sudo botparty-robot setup"
)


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


def _why_rejected(raw: bytes) -> str:
    """A moderator can take a robot offline. A new connection code would not help then."""

    try:
        answer = parse_json(raw)
    except ValueError:
        answer = None
    message = str(answer.get("message") or "") if isinstance(answer, dict) else ""
    return redact_text(message)[:200] if "moderator" in message else TOKEN_REJECTED_MESSAGE


class ClientAuthenticator:
    def __init__(self, config: RobotConfig, session: Callable[[], aiohttp.ClientSession]) -> None:
        self._config = config
        self._session = session

    async def claim(self) -> ClaimResponse | AuthFailure:
        body: dict[str, object] = {
            "claimToken": self._config.server.claim_token,
            "deviceKey": self._config.server.device_key,
        }
        try:
            async with self._session().post(
                f"{self._config.server.url}/api/v1/robots/claim",
                json=body,
                timeout=aiohttp.ClientTimeout(total=10),
                allow_redirects=False,
            ) as response:
                raw = await response.read()
                if response.status in (401, 403):
                    return AuthFailure("token_rejected", _why_rejected(raw))
                if response.status not in (200, 201):
                    return AuthFailure(
                        "unreachable", f"The BotParty server answered with HTTP {response.status}."
                    )
        except (aiohttp.ClientError, OSError, TimeoutError) as exc:
            return AuthFailure(
                "unreachable", f"The BotParty server cannot be reached ({type(exc).__name__})."
            )
        try:
            claim = ClaimResponse.model_validate(parse_json(raw))
        except ValueError:
            return AuthFailure("bad_response", "The BotParty server sent an unreadable answer.")
        try:
            claim.livekit_url = clean_livekit_url(
                claim.livekit_url, allow_insecure=self._config.server.allow_insecure
            )
        except ValueError as exc:
            return AuthFailure("bad_response", str(exc))
        return claim
