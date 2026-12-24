import stat

import pytest
from pydantic import ValidationError

from botparty_robot.device_state import (
    DeviceStateError,
    load_or_create_device_key,
)
from botparty_robot.video.base import BaseVideoProfile


def test_managed_streamer_directory_uses_service_state(monkeypatch, tmp_path) -> None:
    profile = object.__new__(BaseVideoProfile)
    monkeypatch.setenv("BOTPARTY_STATE_DIR", str(tmp_path / "state"))
    assert profile.managed_streamer_dir() == tmp_path / "state" / "bin"

    monkeypatch.setenv("BOTPARTY_STREAMER_DIR", str(tmp_path / "custom"))
    assert profile.managed_streamer_dir() == tmp_path / "custom"


def test_device_key_is_stable_private_and_rejects_symlinks(tmp_path) -> None:
    state = tmp_path / "state"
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
    with pytest.raises(DeviceStateError, match="only the robot can read"):
        load_or_create_device_key(state)
