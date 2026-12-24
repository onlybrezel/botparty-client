from pathlib import Path

import pytest
from pydantic import ValidationError

from botparty_robot.__main__ import ConfigLoadError, _load_config_from
from botparty_robot.config import (
    CameraConfig,
    CameraStreamConfig,
    RobotConfig,
    ServerConfig,
    VideoConfig,
    normalize_cameras,
    normalize_livekit_url,
)


def test_duplicate_camera_ids_are_rejected():
    with pytest.raises(ValidationError, match="camera ids must be unique"):
        RobotConfig(
            server=ServerConfig(claim_token="claim-token"),
            cameras=[
                CameraStreamConfig(id="front"),
                CameraStreamConfig(id="front"),
            ],
        )


def test_normalize_cameras_merges_overrides():
    config = RobotConfig(
        server=ServerConfig(claim_token="claim-token"),
        camera=CameraConfig(device="/dev/video0", width=1280, height=720, fps=30),
        video=VideoConfig(type="ffmpeg", options={"thread_queue_size": 4}),
        cameras=[
            CameraStreamConfig(id="front", device="/dev/video2", width=640, height=480),
            CameraStreamConfig(id="rear", role="secondary"),
        ],
    )

    normalized = normalize_cameras(config)

    assert len(normalized) == 2
    assert normalized[0].id == "front"
    assert normalized[0].camera.device == "/dev/video2"
    assert normalized[0].camera.width == 640
    assert normalized[0].video.options.get("thread_queue_size") == 4
    assert normalized[0].video.options.get("camera_id") == "front"
    assert normalized[1].id == "rear"


def test_normalize_livekit_url_strips_rtc_suffix():
    assert normalize_livekit_url("wss://botparty.live/rtc") == "wss://botparty.live"
    assert normalize_livekit_url("wss://botparty.live/proxy/rtc/") == "wss://botparty.live/proxy"


def test_load_config_allows_claim_token_env_override(monkeypatch, tmp_path: Path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "server:\n"
        '  api_url: "https://botparty.live"\n'
        '  livekit_url: "wss://botparty.live/rtc"\n'
        '  claim_token: "from-file"\n'
        "video:\n"
        '  type: "ffmpeg"\n'
        "hardware:\n"
        '  type: "none"\n',
        encoding="utf-8",
    )
    config_path.chmod(0o600)
    monkeypatch.setenv("BOTPARTY_CLAIM_TOKEN", "from-env")

    config = _load_config_from(str(config_path))

    assert config.server.claim_token_value() == "from-env"
    assert config.server.livekit_url == "wss://botparty.live"


def test_load_config_defaults_video_to_ffmpeg_when_video_block_is_missing(tmp_path: Path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "server:\n"
        '  api_url: "https://botparty.live"\n'
        '  livekit_url: "wss://botparty.live"\n'
        '  claim_token: "from-file"\n'
        "camera:\n"
        '  device: "/dev/video0"\n'
        "hardware:\n"
        '  type: "none"\n',
        encoding="utf-8",
    )
    config_path.chmod(0o600)

    config = _load_config_from(str(config_path))

    assert config.video.type == "ffmpeg"


def test_load_config_ignores_the_retired_ota_block(tmp_path: Path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        'server:\n  claim_token: "from-file"\nota:\n  enabled: false\n',
        encoding="utf-8",
    )
    config_path.chmod(0o600)

    config = _load_config_from(str(config_path))

    assert not hasattr(config, "ota")


def test_production_mode_rejects_service_owned_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "server:\n  claim_token: test-claim-token\n",
        encoding="utf-8",
    )
    config_path.chmod(0o600)
    monkeypatch.setenv("BOTPARTY_DEPLOYMENT_MODE", "production")

    with pytest.raises(ConfigLoadError, match="root-owned mode 0640"):
        _load_config_from(str(config_path), persist_device_key=False)
