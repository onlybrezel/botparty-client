"""Waiting hardware commands. Only the newest drive command is kept."""

from __future__ import annotations

import asyncio
from collections import deque

from .client_state import QueuedHardwareCommand


class HardwareCommandQueue:
    def __init__(self, capacity: int) -> None:
        self._capacity = capacity
        self._pending: deque[QueuedHardwareCommand] = deque()
        self._available = asyncio.Event()

    def __len__(self) -> int:
        return len(self._pending)

    def offer(self, item: QueuedHardwareCommand) -> tuple[bool, list[QueuedHardwareCommand]]:
        """Add a command. Returns whether it fits and the drive commands it replaces."""

        replaced = self.cancel_motion() if item.motion_id is not None else []
        if len(self._pending) >= self._capacity:
            return False, replaced
        self._pending.append(item)
        self._available.set()
        return True, replaced

    def cancel_motion(self) -> list[QueuedHardwareCommand]:
        cancelled = [item for item in self._pending if item.motion_id is not None]
        self._pending = deque(item for item in self._pending if item.motion_id is None)
        return cancelled

    async def get(self) -> QueuedHardwareCommand:
        while not self._pending:
            self._available.clear()
            await self._available.wait()
        return self._pending.popleft()
