"""The settings the control core reads from the config, all in one place."""

from __future__ import annotations

from typing import Any

from .config import RobotConfig


def _plain(secret: Any) -> str:
    value = secret.get_secret_value() if hasattr(secret, "get_secret_value") else secret
    return str(value or "").strip()


def server_url(config: RobotConfig) -> str:
    """Address of the BotParty server without a trailing slash or API path."""

    server: Any = config.server
    url = str(getattr(server, "url", None) or getattr(server, "api_url", "")).rstrip("/")
    return url.removesuffix("/api/v1")


def allow_insecure(config: RobotConfig) -> bool:
    server: Any = config.server
    return bool(
        getattr(server, "allow_insecure", False)
        or getattr(server, "allow_insecure_dev_transport", False)
    )


def claim_token(config: RobotConfig) -> str:
    return _plain(config.server.claim_token)


def device_key(config: RobotConfig) -> str:
    return _plain(getattr(config.server, "device_key", None))


def movement_deadline_sec(config: RobotConfig) -> float:
    return float(config.safety.max_run_time_ms) / 1000.0


def camera_bitrate_kbps(config: RobotConfig) -> int | None:
    bitrate = getattr(config.camera, "bitrate", None)
    if bitrate is None:
        video: Any = getattr(config, "video", None)
        bitrate = video.options.get("target_bitrate_kbps") if video is not None else None
    return int(bitrate) if isinstance(bitrate, (int, float)) else None
