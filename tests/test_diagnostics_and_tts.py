import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from botparty_robot.config import (
    RobotConfig,
    ServerConfig,
    StateConfig,
    TTSConfig,
)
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
