"""The robot's own key, created on the first start."""

from __future__ import annotations

import os
import re
import secrets
import stat
from pathlib import Path


class DeviceStateError(RuntimeError):
    pass


def load_or_create_device_key(state_dir: Path) -> tuple[str, Path]:
    path = state_dir / "device-key"
    try:
        state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            try:
                with os.fdopen(descriptor, "w") as file:
                    file.write(secrets.token_hex(32) + "\n")
                    file.flush()
                    os.fsync(file.fileno())
            except OSError:  # the card is full; half a key would stop every later start
                path.unlink(missing_ok=True)
                raise
        mode = path.lstat().st_mode
        key = path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError) as exc:
        raise DeviceStateError(f"Cannot read or create {path}: {exc}") from exc
    if not stat.S_ISREG(mode) or mode & 0o077:
        raise DeviceStateError(f"{path} must be a file only the robot can read. Delete it.")
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        raise DeviceStateError(f"{path} is damaged. Delete it and use a new connection code.")
    return key, path
