"""Reads chat messages aloud with espeak."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import threading
import time
from typing import Any

from .audio import resolve_alsa_device
from .config import RobotConfig
from .process_group import helper_environment

logger = logging.getLogger("botparty.tts")

URL = re.compile(r"(https?|ftp)://\S+", re.IGNORECASE)
MESSAGES_PER_MINUTE = 5  # for each sender
SPEECH_TIMEOUT_SEC = 60


class Speech:
    def __init__(self, config: RobotConfig) -> None:
        self.settings = config.tts
        self.enabled = config.tts.enabled
        self.volume = config.tts.volume
        self.last_rejection_code: str | None = None
        self.blocked = {name.strip().lower() for name in config.tts.blocked_senders}
        self._recent: dict[str, list[float]] = {}
        self._lock = threading.Lock()
        self._process: subprocess.Popen[bytes] | None = None
        self._cancelled = 0
        self.espeak = shutil.which("espeak-ng") or shutil.which("espeak")
        self.aplay = shutil.which("aplay")
        self.speaker = "default"
        if self.enabled and not self.can_handle():
            logger.warning("Speech is missing. Run: sudo apt install espeak-ng alsa-utils")
        elif self.enabled:
            self.speaker = resolve_alsa_device(config.tts.speaker, "playback")

    def can_handle(self) -> bool:
        return bool(self.enabled and self.espeak and self.aplay)

    def should_speak(self, message: str, metadata: dict[str, Any] | None = None) -> bool:
        self.last_rejection_code = self._rejection(message, metadata or {})
        return self.last_rejection_code is None

    def _rejection(self, message: str, metadata: dict[str, Any]) -> str | None:
        sender = str(metadata.get("sender") or "").strip().lower()
        if not self.can_handle():
            return "tts_disabled"
        if not message.strip():
            return "tts_empty"
        if len(message) > self.settings.max_characters:
            return "tts_too_long"
        if sender in self.blocked:
            return "tts_sender_blocked"
        if not self.settings.allow_anonymous and (metadata.get("anonymous") or not sender):
            return "tts_anonymous_blocked"
        if URL.search(message):
            return "tts_url_blocked"
        now = time.monotonic()
        recent = {
            name: [spoken for spoken in times if now - spoken < 60]
            for name, times in self._recent.items()
        }
        self._recent = {name: times for name, times in recent.items() if times}
        times = self._recent.setdefault(sender, [])
        if len(times) >= MESSAGES_PER_MINUTE:
            return "tts_rate_limited"
        times.append(now)
        return None

    def run_say(self, message: str, metadata: dict[str, Any] | None = None) -> None:
        """Speak and wait until it is done. Called from a worker thread."""
        if not self.can_handle():
            return
        with self._lock:
            started = self._cancelled
        # espeak counts loudness from 0 to 200. The text goes through stdin, so that a
        # message starting with "-" is not taken for an option.
        loudness = str(self.volume * 2)
        sound = self._run(
            [str(self.espeak), "-v", self.settings.voice, "-a", loudness, "--stdin", "--stdout"],
            message.encode(),
            started,
        )
        if sound:
            self._run([str(self.aplay), "-q", "-D", self.speaker, "-"], sound, started)

    def _run(self, command: list[str], data: bytes, started: int) -> bytes:
        with self._lock:
            if self._cancelled != started:
                return b""
            process = self._process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=helper_environment(),
            )
        try:
            output, error = process.communicate(data, timeout=SPEECH_TIMEOUT_SEC)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise TimeoutError("Speaking took too long.") from None
        with self._lock:
            self._process = None
            if self._cancelled != started:
                return b""
        if process.returncode:
            detail = error.decode(errors="replace").strip().splitlines()
            raise RuntimeError(f"Speech failed: {detail[-1] if detail else command[0]}")
        return output

    def cancel_active(self) -> None:
        with self._lock:
            self._cancelled += 1
            if self._process is not None:
                self._process.kill()

    def mute(self) -> None:
        self.enabled = False
        self.cancel_active()

    def unmute(self) -> None:
        self.enabled = True

    def set_volume(self, level: int) -> None:
        self.volume = max(0, min(level, 100))
