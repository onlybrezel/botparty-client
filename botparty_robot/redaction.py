"""Removes passwords and tokens from texts that leave the robot."""

from __future__ import annotations

import re

_SECRETS = (
    # name: value, also inside longer names such as claim_token or wifi-password
    (r"(?i)((?:token|password|passphrase|secret|credential|(?:api|private|access)[_-]?key)\w*"
     r"[\"']?\s*[:=]\s*)[^\n]+", r"\1(hidden)"),
    (r"(?i)(bearer\s+)[^\s,;\]\}]+", r"\1(hidden)"),
    (r"(?i)(\w+://)[^/@\s]+@", r"\1(hidden)@"),
    (r"\beyJ[\w-]+\.[\w-]+(?:\.[\w-]+)?", "(hidden)"),  # the logins of BotParty and LiveKit
    (r"\b[0-9a-fA-F]{32,}\b", "(hidden)"),  # claim tokens and device keys
)  # fmt: skip


def redact_text(text: str, token: str = "") -> str:
    if token:
        text = text.replace(token, "(hidden)")
    for pattern, replacement in _SECRETS:
        text = re.sub(pattern, replacement, text)
    return text
