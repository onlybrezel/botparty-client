from __future__ import annotations

import threading
import time

import pytest

from botparty_robot.config import parse_config
from botparty_robot.speech import Speech

CHAT = {"sender": "Ann", "anonymous": False}


@pytest.fixture
def programs(monkeypatch, tmp_path):
    """Small scripts named espeak-ng and aplay that write down what they get."""
    (tmp_path / "espeak-ng").write_text(
        f'#!/bin/sh\necho "$@" > {tmp_path}/espeak.args\n/bin/cat\n'
    )
    (tmp_path / "aplay").write_text(
        f'#!/bin/sh\necho "$@" > {tmp_path}/aplay.args\n/bin/cat > {tmp_path}/sound\n'
    )
    for name in ("espeak-ng", "aplay"):
        (tmp_path / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    return tmp_path


def _speech(**tts: object):
    return Speech(parse_config({"tts": {"enabled": True, **tts}}))


def test_speaks_with_voice_volume_and_speaker(programs):
    speech = _speech(voice="de", volume=40, speaker="pulse")
    assert speech.should_speak("--hello", CHAT)
    speech.run_say("--hello", CHAT)
    assert (programs / "espeak.args").read_text() == "-v de -a 80 --stdin --stdout\n"
    assert (programs / "aplay.args").read_text() == "-q -D pulse -\n"
    assert (programs / "sound").read_text() == "--hello"


def test_a_speaker_that_appears_later_is_used(programs):
    speech = _speech(speaker="USB Audio")
    listing = "card 2: Device [USB Audio Device], device 0: USB Audio [USB Audio]"
    script = (
        (programs / "aplay")
        .read_text()
        .replace("#!/bin/sh\n", f'#!/bin/sh\n[ "$1" = -l ] && echo "{listing}" && exit\n')
    )
    (programs / "aplay").write_text(script)
    speech.run_say("hi", CHAT)
    assert (programs / "aplay.args").read_text() == "-q -D plughw:2,0 -\n"


def test_filters(programs):
    speech = _speech(blocked_senders=["Bob"], allow_anonymous=False)
    for message, metadata, reason in (
        (" ", CHAT, "tts_empty"),
        ("hi", {"sender": "BOB"}, "tts_sender_blocked"),
        ("hi", {"sender": "Ann", "anonymous": True}, "tts_anonymous_blocked"),
        ("http://a.b", CHAT, "tts_url_blocked"),
    ):
        assert not speech.should_speak(message, metadata)
        assert speech.last_rejection_code == reason
    assert _speech().should_speak("hi", {"sender": None, "anonymous": True})


def test_rate_limit_counts_each_sender(programs, monkeypatch):
    now = 1000.0
    monkeypatch.setattr("botparty_robot.speech.time.monotonic", lambda: now)
    speech = _speech()
    assert [speech.should_speak("hi", CHAT) for _ in range(6)] == [True] * 5 + [False]
    assert speech.last_rejection_code == "tts_rate_limited"
    assert speech.should_speak("hi", {"sender": "Eve"})
    now += 61
    assert speech.should_speak("hi", CHAT)
    assert list(speech._recent) == ["ann"]


def test_mute_ends_the_current_sentence(programs):
    (programs / "aplay").write_text("#!/bin/sh\nexec /bin/sleep 20\n")
    speech = _speech()
    worker = threading.Thread(target=speech.run_say, args=("hi",))
    worker.start()
    time.sleep(0.3)
    speech.mute()
    worker.join(3)
    assert not worker.is_alive()
    assert not speech.should_speak("hi", CHAT)


def test_missing_programs_give_one_sentence(monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("PATH", str(tmp_path))
    speech = _speech()
    assert caplog.messages == ["Speech is missing. Run: sudo apt install espeak-ng alsa-utils"]
    assert not speech.can_handle()
    speech.run_say("hi")


def test_a_failing_voice_reports_the_reason(programs):
    (programs / "espeak-ng").write_text("#!/bin/sh\necho 'no such voice' >&2\nexit 1\n")
    with pytest.raises(RuntimeError, match="no such voice"):
        _speech().run_say("hi")
