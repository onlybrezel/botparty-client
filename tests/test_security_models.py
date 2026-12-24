import stat

import pytest
from pydantic import ValidationError

from botparty_robot.config import ServerConfig, StateConfig
from botparty_robot.device_state import (
    DeviceStateError,
    load_or_create_device_key,
    validate_trusted_code_file,
)
from botparty_robot.video.base import BaseVideoProfile


def test_custom_code_validation_rejects_writable_files_and_symlinks(tmp_path) -> None:
    source = tmp_path / "custom.py"
    source.write_text("VALUE = 1\n", encoding="utf-8")
    source.chmod(0o664)
    with pytest.raises(DeviceStateError, match="not group/world writable"):
        validate_trusted_code_file(source, owner_uid=source.stat().st_uid)

    source.chmod(0o600)
    link = tmp_path / "custom-link.py"
    link.symlink_to(source)
    with pytest.raises(DeviceStateError, match="non-symlink"):
        validate_trusted_code_file(link, owner_uid=source.stat().st_uid)


def test_managed_streamer_directory_uses_service_state(monkeypatch, tmp_path) -> None:
    profile = object.__new__(BaseVideoProfile)
    monkeypatch.setenv("BOTPARTY_STATE_DIR", str(tmp_path / "state"))
    assert profile.managed_streamer_dir() == tmp_path / "state" / "bin"

    monkeypatch.setenv("BOTPARTY_STREAMER_DIR", str(tmp_path / "custom"))
    assert profile.managed_streamer_dir() == tmp_path / "custom"


@pytest.mark.parametrize(
    "api_url,livekit_url",
    [
        ("http://example.com", "wss://example.com"),
        ("https://user:pass@example.com", "wss://example.com"),
        ("https://example.com", "ws://example.com"),
    ],
)
def test_nonlocal_or_credentialed_transport_is_rejected(api_url: str, livekit_url: str) -> None:
    with pytest.raises(ValidationError):
        ServerConfig(
            api_url=api_url,
            livekit_url=livekit_url,
            claim_token="claim-token",
            allow_insecure_dev_transport=True,
        )


def test_loopback_transport_requires_explicit_opt_in() -> None:
    with pytest.raises(ValidationError):
        ServerConfig(
            api_url="http://127.0.0.1:3000",
            livekit_url="ws://127.0.0.1:7880",
            claim_token="claim-token",
        )
    config = ServerConfig(
        api_url="http://127.0.0.1:3000",
        livekit_url="ws://127.0.0.1:7880",
        claim_token="claim-token",
        allow_insecure_dev_transport=True,
    )
    assert config.api_url.startswith("http://")


def test_device_key_is_stable_private_and_rejects_symlinks(tmp_path) -> None:
    state = StateConfig(directory=tmp_path / "state")
    first, path = load_or_create_device_key(state)
    second, second_path = load_or_create_device_key(state)
    assert first == second
    assert path == second_path
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700

    path.unlink()
    target = tmp_path / "other"
    target.write_text("0" * 64, encoding="ascii")
    path.symlink_to(target)
    with pytest.raises(DeviceStateError, match="symlink"):
        load_or_create_device_key(state)
