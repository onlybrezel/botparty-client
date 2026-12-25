import stat

import pytest

from botparty_robot.device_state import (
    DeviceStateError,
    load_or_create_device_key,
)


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


def test_a_full_card_leaves_no_half_key_behind(tmp_path, monkeypatch) -> None:
    def full(_descriptor: int) -> None:
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr("botparty_robot.device_state.os.fsync", full)
        with pytest.raises(DeviceStateError, match="No space left"):
            load_or_create_device_key(tmp_path)
    assert load_or_create_device_key(tmp_path)[0]
