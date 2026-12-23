import asyncio
import json
import logging
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace

import pytest

from botparty_robot.client_state import DiagnosticRecord, DiagnosticsBufferHandler, redact_text
from botparty_robot.config import (
    DiagnosticsConfig,
    RobotConfig,
    ServerConfig,
    StateConfig,
    TTSConfig,
)
from botparty_robot.diagnostics import DiagnosticsUploader
from botparty_robot.tts.base import BaseTTSProfile
from botparty_robot.tts.common import getenv_or_option


class _TTS(BaseTTSProfile):
    profile_name = "test"

    def say(self, message: str, metadata: dict | None = None) -> None:
        del message, metadata


def _tts_config(state_directory: Path | None = None, **overrides: object) -> RobotConfig:
    values: dict[str, object] = {
        "enabled": True,
        "type": "espeak",
        "allow_anonymous": False,
        "max_characters": 20,
        "rate_limit_count": 2,
        "rate_limit_window_sec": 60,
        "daily_character_budget": 30,
    }
    values.update(overrides)
    return RobotConfig(
        server=ServerConfig(claim_token="claim-token"),
        tts=TTSConfig(**values),
        state=StateConfig(directory=state_directory),
    )


def test_diagnostics_sequences_are_stable_and_secrets_are_redacted() -> None:
    records: deque[DiagnosticRecord] = deque(maxlen=10)
    handler = DiagnosticsBufferHandler(records)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger = logging.getLogger("test.diagnostics")

    handler.emit(
        logger.makeRecord(
            logger.name,
            logging.INFO,
            __file__,
            1,
            "Authorization: Bearer abc claim_token=def https://user:pass@example.com",
            (),
            None,
        )
    )
    handler.emit(logger.makeRecord(logger.name, logging.INFO, __file__, 2, "safe", (), None))

    assert [record.sequence for record in records] == [1, 2]
    assert "abc" not in records[0].line
    assert "def" not in records[0].line
    assert "user:pass" not in records[0].line
    assert "[REDACTED]" in records[0].line
    aws_test_key = "AK" + "IA1234567890ABCDEF"
    assert aws_test_key not in redact_text(aws_test_key)


def test_tts_enforces_sender_content_rate_and_budget_limits(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr("botparty_robot.tts.base.set_alsa_volume", lambda *_args: None)
    profile = _TTS(_tts_config(tmp_path))
    sender = {"sender": "viewer-1"}

    assert profile.should_speak("hello", sender) is True
    assert profile.should_speak("again", sender) is True
    assert profile.should_speak("third", sender) is False
    assert profile.should_speak("https://example.com", {"sender": "viewer-2"}) is False
    assert profile.should_speak("x" * 21, {"sender": "viewer-2"}) is False
    assert profile.should_speak("anonymous", None) is False


def test_cloud_tts_requires_explicit_data_processing_consent(monkeypatch) -> None:
    monkeypatch.setattr("botparty_robot.tts.base.set_alsa_volume", lambda *_args: None)
    profile = _TTS(_tts_config())
    profile.profile_name = "google_cloud"
    assert profile.should_speak("hello", {"sender": "viewer"}) is False


def test_tts_sender_rate_state_stays_bounded_under_identity_flood(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr("botparty_robot.tts.base.set_alsa_volume", lambda *_args: None)
    monkeypatch.setattr(_TTS, "_consume_daily_budget", lambda *_args: True)
    profile = _TTS(_tts_config(tmp_path, rate_limit_count=2))
    logging.disable(logging.CRITICAL)
    try:
        for index in range(100_000):
            profile.should_speak("x", {"sender": f"sender-{index}"})
    finally:
        logging.disable(logging.NOTSET)

    assert len(profile._recent_messages) <= 1024
    assert len(profile._recent_messages["rate-limit-overflow"]) <= 2


def test_tts_sender_rate_state_drops_expired_senders(monkeypatch, tmp_path) -> None:
    clock = SimpleNamespace(now=0.0)
    budget = SimpleNamespace(available=True)
    monkeypatch.setattr("botparty_robot.tts.base.set_alsa_volume", lambda *_args: None)
    monkeypatch.setattr(_TTS, "_consume_daily_budget", lambda *_args: budget.available)
    profile = _TTS(_tts_config(tmp_path, rate_limit_count=1))
    monkeypatch.setattr("botparty_robot.tts.base.time.monotonic", lambda: clock.now)

    def speak(sender: str, at: float) -> bool:
        clock.now = at
        return profile.should_speak("x", {"sender": sender})

    assert speak("first", 0)
    assert speak("second", 10)
    # A rejected retry must neither extend nor reorder the sender's window.
    assert not speak("first", 20)
    assert profile.last_rejection_code == "tts_rate_limited"
    assert speak("third", 61)
    assert list(profile._recent_messages) == ["second", "third"]
    assert speak("first", 62)
    assert not speak("second", 70)

    budget.available = False
    assert not speak("fourth", 71)
    assert profile.last_rejection_code == "tts_budget_exhausted"
    assert list(profile._recent_messages) == ["third", "first"]


def test_cloud_secret_files_must_be_private_regular_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("UNSET_KEY", raising=False)
    monkeypatch.delenv("UNSET_KEY_FILE", raising=False)
    private = tmp_path / "private-key"
    private.write_text("credential-value\n", encoding="utf-8")
    private.chmod(0o600)
    assert getenv_or_option({"access_key_file": str(private)}, "access_key", "UNSET_KEY") == (
        "credential-value"
    )

    private.chmod(0o644)
    assert getenv_or_option({"access_key_file": str(private)}, "access_key", "UNSET_KEY") == ""

    private.chmod(0o600)
    linked = tmp_path / "linked-key"
    linked.symlink_to(private)
    assert getenv_or_option({"access_key_file": str(linked)}, "access_key", "UNSET_KEY") == ""


class _UploadResponse:
    content_type = "application/json"

    def __init__(self, status: int, ack_sequence: int | None = None) -> None:
        self.status = status
        self._ack_sequence = ack_sequence

    async def __aenter__(self) -> "_UploadResponse":
        return self

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        return None

    @property
    def content(self) -> "_UploadResponse":
        return self

    async def read(self, limit: int) -> bytes:
        payload = {} if self._ack_sequence is None else {"ackSequence": self._ack_sequence}
        return json.dumps(payload).encode()[:limit]


class _UploadSession:
    def __init__(self, responses: list[_UploadResponse]) -> None:
        self._responses = deque(responses)
        self.payloads: list[dict[str, object]] = []

    def post(
        self, endpoint: str, *, json, headers, timeout, allow_redirects=False
    ) -> _UploadResponse:
        assert allow_redirects is False
        del endpoint, headers, timeout
        self.payloads.append(json)
        return self._responses.popleft()


def test_diagnostics_retry_partial_ack_and_deque_wrap_are_bounded() -> None:
    records: deque[DiagnosticRecord] = deque(maxlen=3)
    now = time.time()
    for sequence in range(1, 5):
        records.append(DiagnosticRecord(sequence, now, f"line-{sequence}"))
    assert [record.sequence for record in records] == [2, 3, 4]

    session = _UploadSession(
        [
            _UploadResponse(503),
            _UploadResponse(200, ack_sequence=3),
            _UploadResponse(204),
        ]
    )
    uploader = DiagnosticsUploader(
        config=DiagnosticsConfig(upload_enabled=True, batch_lines=3),
        api_url="https://botparty.live",
        records=records,
        session=lambda: session,  # type: ignore[arg-type]
        auth_token=lambda: "robot-token",
        client_id=lambda: "robot-1",
    )

    async def _scenario() -> None:
        assert await uploader.upload_once(now + 60) is False
        assert [record.sequence for record in records] == [2, 3, 4]
        assert await uploader.upload_once(now + 60) is True
        assert uploader.acked_sequence == 3
        assert [record.sequence for record in records] == [4]
        assert await uploader.upload_once(now + 60) is True
        assert list(records) == []

    asyncio.run(_scenario())
    assert session.payloads[0]["sequenceStart"] == 2
    assert session.payloads[0]["sequenceEnd"] == 4
    assert session.payloads[1] == session.payloads[0]


def test_diagnostics_rejects_ack_outside_the_sent_batch() -> None:
    now = time.time()
    records = deque([DiagnosticRecord(10, now, "line")], maxlen=3)
    session = _UploadSession([_UploadResponse(200, ack_sequence=99)])
    uploader = DiagnosticsUploader(
        config=DiagnosticsConfig(upload_enabled=True),
        api_url="https://botparty.live",
        records=records,
        session=lambda: session,  # type: ignore[arg-type]
        auth_token=lambda: "robot-token",
        client_id=lambda: "robot-1",
    )

    with pytest.raises(ValueError, match="outside the batch"):
        asyncio.run(uploader.upload_once(now + 60))
    assert [record.sequence for record in records] == [10]
