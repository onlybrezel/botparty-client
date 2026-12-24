"""Unknown fields are ignored and null means missing."""

from __future__ import annotations

import pytest
from fake_backend import actions_message, command_message

from botparty_robot.protocol import (
    ControlCommand,
    RemoteAction,
    RemoteActionsPayload,
    parse_json,
)


def test_command() -> None:
    data = command_message("speed", {"level": 3}, buttonId=None, newField=[1])["data"]
    command = ControlCommand.model_validate(data)
    assert (command.command, command.value) == ("speed", {"level": 3})
    assert command.command_id == data["commandId"]
    empty = ControlCommand.model_validate({"command": "forward", "value": None, "metadata": None})
    assert empty.value is None


def test_actions_with_video_settings() -> None:
    stream = {"targetBitrateKbps": 800, "activeCameraId": None, "cameras": []}
    message = actions_message("set_log_stream", stream=stream, durationSec=60)
    payload = RemoteActionsPayload.model_validate(message["data"])
    assert payload.stream is not None
    assert payload.stream.target_bitrate_kbps == 800
    assert payload.stream.active_camera_id is None
    assert RemoteAction.model_validate(payload.actions[0]).duration_sec == 60
    assert RemoteActionsPayload.model_validate({"stream": None, "actions": []}).stream is None


@pytest.mark.parametrize("raw", ['{"value": NaN}', "[Infinity]", "[-Infinity]"])
def test_json_without_real_numbers_is_refused(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_json(raw)
