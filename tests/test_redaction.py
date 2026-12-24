from __future__ import annotations

import pytest

from botparty_robot.redaction import redact_text


@pytest.mark.parametrize(
    "line",
    [
        "claim_token: hunter2",
        '{"robotAuthToken":"hunter2"}',
        "wifi_password: my dog hunter2",
        "Authorization: Bearer hunter2",
        "rtsp://user:hunter2@camera.local/stream",
        "signed in with eyJhbGciOi.hunter2hunter2.abc",
    ],
)
def test_secrets_are_hidden(line: str) -> None:
    assert "hunter2" not in redact_text(line)


def test_the_own_token_and_long_codes_are_hidden() -> None:
    assert redact_text("got hunter2", "hunter2") == "got (hidden)"
    assert redact_text(f"key {'ab' * 32}") == "key (hidden)"
    line = "2026-01-01 10:00:00 [INFO] botparty: BotParty robot client, https://botparty.live"
    assert redact_text(line) == line
