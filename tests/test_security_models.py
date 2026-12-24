import stat

import pytest
from pydantic import ValidationError

from botparty_robot.config import ServerConfig, StateConfig
from botparty_robot.device_state import (
    DeviceStateError,
    load_or_create_device_key,
    validate_trusted_code_file,
)
from botparty_robot.protocol import (
    ClaimRequest,
    ClaimResponse,
    ControlCommand,
    RemoteAction,
    validate_bounded_json,
    validate_command_value,
)
from botparty_robot.video.base import BaseVideoProfile


def test_custom_code_validation_rejects_writable_files_and_symlinks(tmp_path) -> None:
    source = tmp_path / "custom.py"
    source.write_text("VALUE = 1\n", encoding="utf-8")
    source.chmod(0o664)
    with pytest.raises(DeviceStateError, match="not group/world writable"):
        validate_trusted_code_file(source, owner_uid=source.stat().st_uid)

    source.chmod(0o600)
    link = tmp_path / "custom-link.py"
    link.symlink_to(source)
    with pytest.raises(DeviceStateError, match="non-symlink"):
        validate_trusted_code_file(link, owner_uid=source.stat().st_uid)


def test_managed_streamer_directory_uses_service_state(monkeypatch, tmp_path) -> None:
    profile = object.__new__(BaseVideoProfile)
    monkeypatch.setenv("BOTPARTY_STATE_DIR", str(tmp_path / "state"))
    assert profile.managed_streamer_dir() == tmp_path / "state" / "bin"

    monkeypatch.setenv("BOTPARTY_STREAMER_DIR", str(tmp_path / "custom"))
    assert profile.managed_streamer_dir() == tmp_path / "custom"


@pytest.mark.parametrize(
    "api_url,livekit_url",
    [
        ("http://example.com", "wss://example.com"),
        ("https://user:pass@example.com", "wss://example.com"),
        ("https://example.com", "ws://example.com"),
    ],
)
def test_nonlocal_or_credentialed_transport_is_rejected(api_url: str, livekit_url: str) -> None:
    with pytest.raises(ValidationError):
        ServerConfig(
            api_url=api_url,
            livekit_url=livekit_url,
            claim_token="claim-token",
            allow_insecure_dev_transport=True,
        )


def test_loopback_transport_requires_explicit_opt_in() -> None:
    with pytest.raises(ValidationError):
        ServerConfig(
            api_url="http://127.0.0.1:3000",
            livekit_url="ws://127.0.0.1:7880",
            claim_token="claim-token",
        )
    config = ServerConfig(
        api_url="http://127.0.0.1:3000",
        livekit_url="ws://127.0.0.1:7880",
        claim_token="claim-token",
        allow_insecure_dev_transport=True,
    )
    assert config.api_url.startswith("http://")


def test_device_key_is_stable_private_and_rejects_symlinks(tmp_path) -> None:
    state = StateConfig(directory=tmp_path / "state")
    first, path = load_or_create_device_key(state)
    second, second_path = load_or_create_device_key(state)
    assert first == second
    assert path == second_path
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700

    path.unlink()
    target = tmp_path / "other"
    target.write_text("0" * 64, encoding="ascii")
    path.symlink_to(target)
    with pytest.raises(DeviceStateError, match="symlink"):
        load_or_create_device_key(state)


def test_control_protocol_rejects_unknown_privileged_fields() -> None:
    valid = {
        "commandId": "29fa15ec-54a1-4a2b-9562-5fef04b507be",
        "command": "forward",
        "timestamp": 123.0,
    }
    assert ControlCommand.model_validate(valid).command == "forward"
    with pytest.raises(ValidationError):
        ControlCommand.model_validate({**valid, "privileged": True})


@pytest.mark.parametrize(
    "value",
    [
        {"nested": {"again": {"more": {"depth": {"six": {"seven": {"eight": 1}}}}}}},
        {f"key-{index}": index for index in range(65)},
        [0] * 129,
        "x" * 4097,
        float("inf"),
        2**53 + 1,
    ],
)
def test_command_payload_rejects_unbounded_or_non_interoperable_json(value) -> None:
    with pytest.raises(ValidationError):
        ControlCommand.model_validate(
            {
                "commandId": "command-1",
                "command": "test",
                "timestamp": 123.0,
                "value": value,
            }
        )


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ([list(range(4)) for _ in range(128)], "too many nodes"),
        ({"": 1}, "key is invalid"),
        ({1: "value"}, "key is invalid"),
        ({"x" * 129: 1}, "key is invalid"),
        (("not", "json"), "not JSON-compatible"),
    ],
)
def test_bounded_json_rejects_node_key_and_type_limits(value, message) -> None:
    with pytest.raises(ValueError, match=message):
        validate_bounded_json(value)


def test_bounded_json_accepts_all_interoperable_scalar_and_container_types() -> None:
    value = {"none": None, "bool": True, "int": 2**53, "float": 1.5, "items": ["ok"]}
    assert validate_bounded_json(value) is value


def test_command_value_schemas_are_closed_before_profile_dispatch() -> None:
    assert validate_command_value("forward", None, is_motion=True) is None
    assert validate_command_value("forward", 100, is_motion=True) == 100
    assert validate_command_value("left", {"x": -1, "y": 0.5}, is_motion=True) == {
        "x": -1,
        "y": 0.5,
    }
    assert validate_command_value("tts:say", {"text": "hello", "sender": "viewer"}) == {
        "text": "hello",
        "sender": "viewer",
    }
    assert validate_command_value("say", "hello") == "hello"
    assert validate_command_value("tts:volume", {"level": 75}) == {"level": 75}
    assert validate_command_value("tts.volume", 0) == 0
    with pytest.raises(ValueError, match="must not be boolean"):
        validate_command_value("forward", True, is_motion=True)
    with pytest.raises(ValueError, match="motion value"):
        validate_command_value("forward", 101, is_motion=True)
    with pytest.raises(ValueError, match="motion value"):
        validate_command_value("forward", {"x": 2, "y": 0}, is_motion=True)
    with pytest.raises(ValueError, match="unknown fields"):
        validate_command_value("tts:say", {"text": "hello", "nested": {}})
    with pytest.raises(ValueError, match="text must be a string"):
        validate_command_value("tts:say", {"text": 7})
    with pytest.raises(ValueError, match="anonymous flag"):
        validate_command_value("tts:say", {"text": "hello", "anonymous": "yes"})
    with pytest.raises(ValueError, match="identity fields"):
        validate_command_value("tts:say", {"text": "hello", "sender": 7})
    with pytest.raises(ValueError, match="closed speech object"):
        validate_command_value("tts:say", ["hello"])
    with pytest.raises(ValueError, match="volume must be numeric"):
        validate_command_value("tts:volume", True)
    with pytest.raises(ValueError, match="volume must be numeric"):
        validate_command_value("tts:volume", "loud")
    with pytest.raises(ValueError, match="between 0 and 100"):
        validate_command_value("tts:volume", 101)
    with pytest.raises(ValueError, match="do not accept"):
        validate_command_value("led_on", 1, hardware_command=True)


def test_claim_request_requires_hex_device_key_and_bounded_capabilities() -> None:
    request = ClaimRequest(
        claim_token="claim-token",
        device_key="d" * 64,
        capabilities={"hardware": "none"},
    )
    assert request.model_dump(by_alias=True)["deviceKey"] == "d" * 64
    with pytest.raises(ValidationError):
        ClaimRequest(claim_token="claim-token", device_key="z" * 64)
    with pytest.raises(ValidationError):
        ClaimRequest(
            claim_token="claim-token",
            device_key="d" * 64,
            capabilities={"payload": "x" * 4097},
        )
    with pytest.raises(ValidationError, match="must not be blank"):
        ClaimRequest(claim_token="   ", device_key="d" * 64)
    with pytest.raises(ValidationError, match="publish camera id is invalid"):
        ClaimRequest(claim_token="claim-token", device_key="d" * 64, publish_camera_ids=[" "])
    with pytest.raises(ValidationError, match="must be unique"):
        ClaimRequest(
            claim_token="claim-token",
            device_key="d" * 64,
            publish_camera_ids=["camera", "camera"],
        )


def test_remote_action_schema_is_closed_and_scope_aware() -> None:
    action = RemoteAction.model_validate(
        {"type": "reset_safety", "actionId": "action-1", "scopes": ["SAFETY:RESET"]}
    )
    assert action.scopes == ["safety:reset"]
    with pytest.raises(ValidationError):
        RemoteAction.model_validate({"type": "shell", "command": "id"})
    with pytest.raises(ValidationError):
        RemoteAction.model_validate({"type": "restart_video", "durationSec": 30})


def test_claim_protocol_bounds_publish_tokens_and_version() -> None:
    base = {
        "token": "token",
        "robotId": "robot-1",
        "livekitUrl": "wss://botparty.live",
        "robotAuthToken": "robot-auth",
    }
    with pytest.raises(ValidationError, match="at most eight"):
        ClaimResponse.model_validate(
            {**base, "publishTokens": {f"camera-{index}": "token" for index in range(9)}}
        )
    with pytest.raises(ValidationError, match="invalid camera id"):
        ClaimResponse.model_validate({**base, "publishTokens": {" ": "token"}})
    with pytest.raises(ValidationError, match="unsupported protocol version"):
        ClaimResponse.model_validate({**base, "protocolVersion": 2})


def test_remote_action_scope_validation_rejects_blank_and_duplicates() -> None:
    with pytest.raises(ValidationError, match="non-empty strings"):
        RemoteAction.model_validate({"actionId": "one", "type": "restart_tts", "scopes": [" "]})
    with pytest.raises(ValidationError, match="unique"):
        RemoteAction.model_validate(
            {"actionId": "two", "type": "restart_tts", "scopes": ["Speak:X", "speak:x"]}
        )
