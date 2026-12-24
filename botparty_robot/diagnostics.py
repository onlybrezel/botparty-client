"""Sends the client's own log to the dashboard while the owner is looking at it."""

from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Callable, Coroutine
from typing import Any

from .redaction import redact_text

BUFFER_LINES = 400
BATCH_LINES = 50
MAX_LINE_LENGTH = 4_000


class LogStream(logging.Handler):
    """Keeps the latest log lines without secrets and uploads them on request."""

    def __init__(self, secrets: tuple[str, ...] = ()) -> None:
        super().__init__(level=logging.INFO)
        self.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        self._secrets = secrets
        self._lines: deque[str] = deque(maxlen=BUFFER_LINES)
        self._batch: list[str] = []
        self._enabled_until = 0.0

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = redact_text(self.format(record), self._secrets)
        except Exception:
            return
        self._lines.append(line[:MAX_LINE_LENGTH])

    def enable(self, seconds: float) -> None:
        self._enabled_until = time.monotonic() + seconds

    async def upload(self, post: Callable[[dict[str, Any]], Coroutine[Any, Any, bool]]) -> None:
        """Send the next lines. A batch that did not arrive is sent again."""

        if time.monotonic() >= self._enabled_until:
            return
        if not self._batch:
            count = min(BATCH_LINES, len(self._lines))
            self._batch = [self._lines.popleft() for _ in range(count)]
        if self._batch and await post({"lines": self._batch}):
            self._batch = []
