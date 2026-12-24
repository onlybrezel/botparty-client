"""botparty-robot report: a small ZIP for a bug report, without the token."""

from __future__ import annotations

import os
import platform
import re
import zipfile
from pathlib import Path

from . import __version__
from .check import run_check
from .config import ConfigError, load_config
from .devices import Computer
from .redaction import redact_text

SECRET_LINE = re.compile(r"(?im)^(\s*[\w-]*(?:token|password|secret|key)[\w-]*\s*:).*$")
LONG_CODE = re.compile(r"\b[0-9a-fA-F]{32,}\b")


def _clean(text: str, token: str) -> str:
    if token:
        text = text.replace(token, "(hidden)")
    text = LONG_CODE.sub("(hidden)", SECRET_LINE.sub(r"\1 (hidden)", text))
    return redact_text(text)


def write_report(config_path: Path, output: Path, computer: Computer) -> None:
    try:
        token = load_config(config_path).server.claim_token
    except ConfigError:
        token = ""
    model = Path("/proc/device-tree/model")
    system = [
        f"client {__version__}",
        f"python {platform.python_version()}",
        platform.platform(),
        model.read_text(encoding="utf-8").strip("\0") if model.exists() else platform.machine(),
    ]
    files = {
        "check.txt": "\n".join(str(result) for result in run_check(config_path, computer)),
        "config.yaml": (
            config_path.read_text(encoding="utf-8", errors="replace")
            if config_path.exists()
            else "missing"
        ),
        "log.txt": computer.service_log(),
        "system.txt": "\n".join(system),
    }
    descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as handle, zipfile.ZipFile(handle, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, _clean(text, token) + "\n", zipfile.ZIP_DEFLATED)
    owner = os.environ.get("SUDO_UID", "")
    if os.geteuid() == 0 and owner.isdecimal():  # so that you can attach it without sudo
        os.chown(output, int(owner), -1)
