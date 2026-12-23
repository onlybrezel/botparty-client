"""HUD overlay profile inspired by RemoTV's ffmpeg-hud."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .base import BaseVideoProfile


class VideoProfile(BaseVideoProfile):
    profile_name = "ffmpeg_hud"

    def capture_mode(self) -> str:
        return "opencv"

    def transform_rgba(self, frame_rgba: Any, frame_width: int, frame_height: int) -> Any:
        try:
            import cv2
        except ImportError:
            return frame_rgba

        image = frame_rgba.copy()
        cv2.rectangle(image, (12, 12), (340, 84), (0, 0, 0, 150), cv2.FILLED)
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cv2.putText(
            image,
            f"BotParty HUD  {now}",
            (24, 33),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.48,
            (255, 255, 255, 255),
            1,
            cv2.LINE_AA,
        )
        cv2.putText(
            image,
            f"{self.config.hardware.type}  {frame_width}x{frame_height}",
            (24, 59),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.48,
            (150, 220, 255, 255),
            1,
            cv2.LINE_AA,
        )
        return image
