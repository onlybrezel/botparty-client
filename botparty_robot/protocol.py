"""Messages exchanged with the BotParty server.

Unknown fields are ignored and null means the same as a missing field.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

MAX_MESSAGE_BYTES = 64 * 1024


def parse_json(raw: str | bytes) -> Any:
    """Parse JSON and refuse NaN and Infinity, which no motor can handle."""

    def refuse(constant: str) -> None:
        raise ValueError(f"{constant} is not a valid number")

    return json.loads(raw, parse_constant=refuse)


class WireModel(BaseModel):
    model_config = ConfigDict(
        extra="ignore",
        populate_by_name=True,
        alias_generator=to_camel,
        hide_input_in_errors=True,
    )

    @model_validator(mode="before")
    @classmethod
    def _null_means_missing(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return {key: value for key, value in data.items() if value is not None}
        return data


class StreamPolicy(WireModel):
    target_bitrate_kbps: int | None = None
    active_camera_id: str | None = None
    send_cameras: str | None = None  # ALL, or ONE for only the active camera
    pictures: dict[str, str] = Field(default_factory=dict)  # camera id: a name from PICTURES
    efficiency_mode: bool = True  # pause the video while nobody is watching


class ClaimResponse(WireModel):
    robot_id: str = Field(min_length=1)
    token: str = Field(min_length=1)
    livekit_url: str = Field(min_length=1)
    robot_auth_token: str = Field(min_length=1)
    stream: StreamPolicy | None = None


class ControlCommand(WireModel):
    command: str = Field(min_length=1, max_length=64)
    command_id: str | None = None
    value: Any = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ControlAck(WireModel):
    command_id: str
    status: Literal["ACK", "NACK"]
    message: str | None = None


class RemoteAction(WireModel):
    id: str = Field(min_length=1)
    type: str
    duration_sec: float | None = None


class RemoteActionsPayload(WireModel):
    stream: StreamPolicy | None = None
    actions: list[Any] = Field(default_factory=list)
