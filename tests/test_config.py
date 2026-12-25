from __future__ import annotations

import pytest

from botparty_robot.config import (
    ConfigError,
    RobotConfig,
    load_config,
    parse_config,
)

TOKEN = "a1" * 24

OLD_CONFIG = {
    "server": {
        "api_url": "https://robots.example.org/",
        "livekit_url": "wss://robots.example.org",
        "claim_token": TOKEN,
        "allow_insecure_dev_transport": False,
        "report_capabilities_in_claim": False,
    },
    "camera": {"device": "/dev/video2", "fps": 25, "backend": "v4l2", "fourcc": "MJPG"},
    "video": {"type": "ffmpeg", "options": {"target_bitrate_kbps": 900}},
    "hardware": {"type": "serial_board", "options": {"device": "/dev/ttyACM0"}},
    "tts": {
        "enabled": True,
        "type": "espeak",
        "playback_device": "USB Audio",
        "options": {"voice": "de"},
        "daily_character_budget": 20000,
    },
    "state": {"directory": None, "device_key_file": "device-key"},
    "telemetry": {"operational_enabled": False},
}


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch):
    for name in ("BOTPARTY_CLAIM_TOKEN", "BOTPARTY_CONFIG", "BOTPARTY_STATE_DIR"):
        monkeypatch.delenv(name, raising=False)


def _hardware(**options: object) -> RobotConfig:
    return parse_config({"hardware": options})


def test_a_token_is_all_a_camera_robot_needs(tmp_path):
    file = tmp_path / "config.yaml"
    file.write_text(f"server:\n  claim_token: {TOKEN}\n")
    config = load_config(file)
    assert config.server.claim_token == TOKEN
    assert config.server.url == "https://botparty.live"
    assert [camera.device for camera in config.cameras] == ["auto"]
    assert (config.microphone, config.hardware.type, config.tts.enabled) == ("off", "none", False)
    assert config.safety.max_run_time_ms == 1000
    assert TOKEN not in repr(config)
    assert config.problems == []


@pytest.mark.parametrize("token", ["", "...", "PASTE_YOUR_CLAIM_TOKEN_HERE", None])
def test_placeholder_is_no_token(token):
    assert parse_config({"server": {"claim_token": token}}).server.claim_token == ""


def test_old_config_keeps_working_and_names_what_changed():
    config = parse_config(OLD_CONFIG)
    assert config.server.url == "https://robots.example.org"
    assert (config.camera.device, config.camera.bitrate) == ("/dev/video2", 900)
    assert config.hardware.type == "serial"
    assert config.hardware.options["device"] == "/dev/ttyACM0"
    assert (config.tts.voice, config.tts.speaker) == ("de", "USB Audio")
    text = "\n".join(config.problems)
    assert "video.options.target_bitrate_kbps is now called camera.bitrate." in text
    assert "server.livekit_url" in text
    assert "Unknown" not in text


@pytest.mark.parametrize(
    ("raw", "hint"),
    [
        ({"hardwear": {"type": "none"}}, 'Unknown setting "hardwear". Did you mean "hardware"?'),
        (
            {"camera": {"widht": 640}},
            'Unknown setting "camera.widht". Did you mean "camera.width"?',
        ),
        ({"hardware": {"type": "l289n"}}, 'Did you mean "l298n"?'),
        ({"camera": {"width": "wide"}}, "camera.width must be a number from 160 to 7680."),
    ],
)
def test_mistakes_give_one_sentence_and_the_robot_still_starts(raw, hint):
    problems = parse_config(raw).problems
    assert len(problems) == 1
    assert hint in problems[0]


@pytest.mark.parametrize("content", [None, "text", 5, [], ["a"], {}])
def test_wrong_shapes_never_crash(content):
    for name in ("server", "camera", "cameras", "video", "hardware", "tts", "state", "safety"):
        parse_config({name: content})
        parse_config({name: {"options": content, "type": content}})


def test_bare_off_and_no_from_yaml(tmp_path):
    file = tmp_path / "config.yaml"
    file.write_text("camera:\n  device: off\nmicrophone: off\ntts:\n  voice: no\n")
    config = load_config(file)
    assert config.cameras == []
    assert (config.camera.device, config.microphone, config.tts.voice) == ("off", "off", "no")


def test_camera_list_uses_the_camera_block_as_default():
    config = parse_config(
        {
            "camera": {"fps": 15},
            "cameras": [
                {"id": "rear", "device": 2, "role": "secondary"},
                {"id": "front", "device": 0, "width": 640, "role": "primary"},
                {"id": "same", "device": "/dev/video0"},
            ],
        }
    )
    assert [camera.id for camera in config.cameras] == ["front", "rear"]
    front, rear = config.cameras
    assert config.camera is front
    assert (front.width, front.fps) == (640, 15)
    assert (rear.device, rear.fps) == ("/dev/video2", 15)
    assert "Cameras front and same have the same device" in config.problems[0]


def test_l298n_pins():
    config = _hardware(type="L298N", left="17, 18", right=[22, 23])
    assert config.hardware.options == {"left": [17, 18], "right": [22, 23]}
    assert config.problems == []

    for wrong in ({"left": [17, 18]}, {"left": [17, 18], "right": [18, 23]}):
        config = _hardware(type="l298n", **wrong)
        assert config.hardware.type == "none"
        assert "four different pins" in config.problems[-1]


def test_old_l298n_pin_lists_are_explained():
    options = {"forward_pins": [17, 22], "backward_pins": [18, 23], "drive_seconds": 0.3}
    config = _hardware(type="l298n", options=options)
    assert config.hardware.type == "none"
    assert "left: [IN1, IN2]" in " ".join(config.problems)


def test_motor_hat_accepts_text_address_and_old_speeds():
    options = {"address": "0x61", "drive_speed": 255, "turn_speed": 128}
    config = _hardware(type="motor-hat", options=options)
    assert config.hardware.options["address"] == 0x61
    assert (config.hardware.options["speed"], config.hardware.options["turn_speed"]) == (100, 50)


def test_moved_adapters_name_the_example():
    config = _hardware(type="mdd10")
    assert config.hardware.type == "none"
    assert "examples/hardware/mdd10.py" in config.problems[0]


def test_custom_robot_keeps_its_own_settings():
    config = _hardware(type="custom", arm=3, options={"speed": 50})
    assert config.hardware.options == {"file": "robot.py", "speed": 50, "arm": 3}
    assert config.problems == []


def test_plain_http_needs_an_explicit_setting():
    with pytest.raises(ConfigError, match="allow_insecure"):
        parse_config({"server": {"url": "http://192.168.1.5:3000"}})
    config = parse_config({"server": {"url": "http://192.168.1.5:3000", "allow_insecure": True}})
    assert config.server.url == "http://192.168.1.5:3000"


def test_file_mistakes_name_the_line(tmp_path):
    file = tmp_path / "config.yaml"
    with pytest.raises(ConfigError, match="No configuration at"):
        load_config(file)
    file.write_text("server:\n\tclaim_token: x\n")
    with pytest.raises(ConfigError, match=r"^config.yaml line 2: use spaces, not tabs.$"):
        load_config(file)
    file.write_text("server:\n  claim_token: x\n camera: 1\n")
    with pytest.raises(ConfigError, match=r"^config.yaml line 3: "):
        load_config(file)


def test_settings_that_are_gone_are_named_and_do_no_harm():
    config = parse_config(
        {
            "state_directory": "/tmp/x",
            "tts": {"max_characters": 5},
            "camera": {"on_demand": True},
            "cameras": [{"id": "front", "device": 0, "publish_mode": "on_demand"}],
            "hardware": {"type": "serial", "payload_mode": "json"},
        }
    )
    text = "\n".join(config.problems)
    gone = (
        "state_directory",
        "tts.max_characters",
        "camera.on_demand",
        "cameras.front.publish_mode",
    )
    for name in (*gone, "hardware.payload_mode"):
        assert name in text
    assert "Unknown" not in text and "instead of JSON" in text


def test_a_camera_can_only_be_turned_by_half():
    assert parse_config({"camera": {"rotate": 180}}).camera.rotate == 180
    config = parse_config({"camera": {"rotate": 90}})
    assert config.camera.rotate == 0
    assert config.problems == ["camera.rotate must be 0 or 180. Using 0 for now."]


def test_environment_overrides(monkeypatch):
    monkeypatch.setenv("BOTPARTY_CLAIM_TOKEN", TOKEN)
    config = parse_config({})
    assert config.server.claim_token == TOKEN
